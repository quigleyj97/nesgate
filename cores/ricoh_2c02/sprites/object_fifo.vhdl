library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

--! @file
--! @brief The object FIFO: the current line's sprite pixels
--! @details Eight @ref sprite_lane "lanes", one per sprite the
--! @ref sprite_evaluation found, hold the sprites' rows on the current line,
--! and a priority encoder picks the pixel to show. Around them:
--!
--! - **Sprite H** decodes H0''-H2'' during the sprite fetches
--!   (@ref Ricoh_2C02_Signal_OBJ_READ) into the four
--!   @ref Ricoh_2C02_Signal_OBJ_RD_ATTR "OBJ_RD" strobes, latched during
--!   `/PCLK`: load the attributes (on the fetch's third dot), the X position
--!   (fourth), and the two pattern bytes (sixth and eighth). H3''-H5'' pick
--!   the lane, so sprite `n` of the temp OAM goes to lane `n`.
--! - **H inversion** latches the horizontal flip (attribute bit 6) while the
--!   attributes are read, and puts the pattern data bus
--!   (@ref Ricoh_2C02_PD) through, reversed if the sprite is flipped, into a
--!   latch open during `/PCLK`. That's ANDed with
--!   @ref Ricoh_2C02_Signal_PD_FIFO, so an empty slot of the temp OAM loads a
--!   transparent row.
--! - @ref Ricoh_2C02_Signal_Z_HPOS goes through three latches, giving the
--!   lanes' start of line, `ZH`, during the first dot's PCLK.
--! - **The priority encoder**: lane `n` wins when it's enabled, its pixel
--!   isn't transparent, sprites aren't clipped (@ref Ricoh_2C02_Signal_CLPO),
--!   and no lower lane wins. Its pixel, palette and priority go to the
--!   picture multiplexer (the `ZCOL` and `ZPRIO` outputs). With no winner
--!   the pixel is transparent, and the palette and priority hold the last
--!   winner's. A lower lane wins even when it's behind the background, which
--!   is how a sprite behind the background can hide a sprite in front of it.
--!   Whether lane 0 wins, latched during PCLK, is
--!   @ref Ricoh_2C02_Signal_SPR0HIT.
--!
--! The die keeps the pixel bits and the priority inverted (`/ZCOL0`,
--! `/ZCOL1`, `/ZPRIO`); the outputs here are all active-high.
--!
--! Every latch is sampled on the @ref metaclock while its enable is high.
entity object_fifo is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBJ_READ
        object_read_OBJ_READ: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_DD "H0''-H5''"
        h_delayed_H_DD: in std_ulogic_vector(5 downto 0);
        --! @ref Ricoh_2C02_Signal_Z_HPOS
        clear_hpos_Z_HPOS: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_VIS
        visible_VIS: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_PD_FIFO
        pattern_enable_PD_FIFO: in std_ulogic;
        --! @ref Ricoh_2C02_PD
        pattern_data_PD: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_CLPO
        clip_sprites_CLPO: in std_ulogic;
        --! @ref Ricoh_2C02_OB
        object_bus_OB: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_ZCOL: the sprite pixel (bits 0-1, the die's
        --! `/ZCOL0`-`/ZCOL1` inverted) and its palette (bits 2-3)
        sprite_color_ZCOL: out std_ulogic_vector(3 downto 0);
        --! @ref Ricoh_2C02_Signal_ZPRIO: the sprite pixel is in front of the
        --! background (the die's `/ZPRIO`, inverted)
        sprite_in_front_ZPRIO: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_SPR0HIT: lane 0 has the pixel (the die's
        --! `/SPR0HIT`, inverted)
        sprite_zero_pixel_SPR0HIT: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBJ_RD_ATTR, for the pattern address register
        read_attribute_OBJ_RD_ATTR: out std_ulogic;
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity object_fifo;

architecture rtl of object_fifo is
    component sprite_lane is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            lane_select: in std_ulogic;
            read_attribute_OBJ_RD_ATTR: in std_ulogic;
            read_x_OBJ_RD_X: in std_ulogic;
            read_a_OBJ_RD_A: in std_ulogic;
            read_b_OBJ_RD_B: in std_ulogic;
            start_ZH: in std_ulogic;
            visible_VIS: in std_ulogic;
            pattern_T: in std_ulogic_vector(7 downto 0);
            object_bus_OB: in std_ulogic_vector(7 downto 0);
            enabled_EN: out std_ulogic;
            pixel_ZCOL: out std_ulogic_vector(1 downto 0);
            palette_ZCOL: out std_ulogic_vector(1 downto 0);
            in_front_ZPRIO: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;

    type pair_array_t is array(0 to 7) of std_ulogic_vector(1 downto 0);

    -- #region Sprite H
    --! `OBJ_RD_ATTR`, `OBJ_RD_X`, `OBJ_RD_A` and `OBJ_RD_B`, latched
    signal read_attribute: std_ulogic := '0';
    signal read_x: std_ulogic := '0';
    signal read_a: std_ulogic := '0';
    signal read_b: std_ulogic := '0';
    -- #endregion

    -- #region H inversion
    --! The horizontal flip of the sprite being loaded (`HINV`)
    signal flip: std_ulogic := '0';
    --! PD, flipped or not
    signal pattern_in: std_ulogic_vector(7 downto 0);
    --! ... latched during /PCLK
    signal pattern_latch: std_ulogic_vector(7 downto 0) := (others => '0');
    --! The pattern to load (`/T0`-`/T7`, inverted)
    signal pattern: std_ulogic_vector(7 downto 0);
    -- #endregion

    -- #region Z_HPOS latches
    signal zh_latch1: std_ulogic := '0';
    signal zh_latch2: std_ulogic := '0';
    signal start_of_line: std_ulogic := '0';
    -- #endregion

    -- #region The lanes and the priority encoder
    --! Lane n is the one being loaded
    signal lane_select: std_ulogic_vector(7 downto 0);
    signal lane_enabled: std_ulogic_vector(7 downto 0);
    signal lane_pixel: pair_array_t;
    signal lane_palette: pair_array_t;
    signal lane_in_front: std_ulogic_vector(7 downto 0);
    --! Lane n wins (`Zn`)
    signal wins: std_ulogic_vector(7 downto 0);
    --! The palette and priority of the last winner
    signal last_palette: std_ulogic_vector(1 downto 0) := (others => '0');
    signal last_in_front: std_ulogic := '0';
    signal sprite_zero_latch: std_ulogic := '0';
    signal winner_pixel: std_ulogic_vector(1 downto 0);
    signal winner_palette: std_ulogic_vector(1 downto 0);
    signal winner_in_front: std_ulogic;
    -- #endregion
begin
    -- #region H inversion
    pattern_in <= pattern_data_PD when flip = '0' else (
        pattern_data_PD(0), pattern_data_PD(1), pattern_data_PD(2), pattern_data_PD(3),
        pattern_data_PD(4), pattern_data_PD(5), pattern_data_PD(6), pattern_data_PD(7)
    );
    pattern <= pattern_latch and (7 downto 0 => pattern_enable_PD_FIFO);
    -- #endregion

    lane_decoder: process(h_delayed_H_DD)
    begin
        lane_select <= (others => '0');
        lane_select(to_integer(unsigned(h_delayed_H_DD(5 downto 3)))) <= '1';
    end process;

    process(metaclock)
        variable decoded: integer range 0 to 7;
    begin
        if rising_edge(metaclock) then
            -- Sprite H: a decoder, enabled by OBJ_READ, and four latches
            if n_pclk = '1' then
                decoded := to_integer(unsigned(h_delayed_H_DD(2 downto 0)));
                read_attribute <= '0';
                read_x <= '0';
                read_a <= '0';
                read_b <= '0';
                if object_read_OBJ_READ = '1' then
                    case decoded is
                        when 2 => read_attribute <= '1';
                        when 3 => read_x <= '1';
                        when 5 => read_a <= '1';
                        when 7 => read_b <= '1';
                        when others => null;
                    end case;
                end if;
            end if;

            -- H inversion
            if (not n_pclk and read_attribute) = '1' then
                flip <= object_bus_OB(6);
            end if;
            if n_pclk = '1' then
                pattern_latch <= pattern_in;
            end if;

            -- Z_HPOS latches
            if n_pclk = '1' then
                zh_latch1 <= clear_hpos_Z_HPOS;
                start_of_line <= zh_latch2;
            end if;
            if pclk = '1' then
                zh_latch2 <= zh_latch1;
            end if;

            -- Priority encoder latches
            if wins /= x"00" then
                last_palette <= winner_palette;
                last_in_front <= winner_in_front;
            end if;
            if pclk = '1' then
                sprite_zero_latch <= wins(0);
            end if;
        end if;
    end process;

    lane0: sprite_lane port map(
        pclk => pclk, n_pclk => n_pclk, lane_select => lane_select(0),
        read_attribute_OBJ_RD_ATTR => read_attribute, read_x_OBJ_RD_X => read_x,
        read_a_OBJ_RD_A => read_a, read_b_OBJ_RD_B => read_b,
        start_ZH => start_of_line, visible_VIS => visible_VIS,
        pattern_T => pattern, object_bus_OB => object_bus_OB,
        enabled_EN => lane_enabled(0), pixel_ZCOL => lane_pixel(0),
        palette_ZCOL => lane_palette(0), in_front_ZPRIO => lane_in_front(0),
        metaclock => metaclock
    );
    lane1: sprite_lane port map(
        pclk => pclk, n_pclk => n_pclk, lane_select => lane_select(1),
        read_attribute_OBJ_RD_ATTR => read_attribute, read_x_OBJ_RD_X => read_x,
        read_a_OBJ_RD_A => read_a, read_b_OBJ_RD_B => read_b,
        start_ZH => start_of_line, visible_VIS => visible_VIS,
        pattern_T => pattern, object_bus_OB => object_bus_OB,
        enabled_EN => lane_enabled(1), pixel_ZCOL => lane_pixel(1),
        palette_ZCOL => lane_palette(1), in_front_ZPRIO => lane_in_front(1),
        metaclock => metaclock
    );
    lane2: sprite_lane port map(
        pclk => pclk, n_pclk => n_pclk, lane_select => lane_select(2),
        read_attribute_OBJ_RD_ATTR => read_attribute, read_x_OBJ_RD_X => read_x,
        read_a_OBJ_RD_A => read_a, read_b_OBJ_RD_B => read_b,
        start_ZH => start_of_line, visible_VIS => visible_VIS,
        pattern_T => pattern, object_bus_OB => object_bus_OB,
        enabled_EN => lane_enabled(2), pixel_ZCOL => lane_pixel(2),
        palette_ZCOL => lane_palette(2), in_front_ZPRIO => lane_in_front(2),
        metaclock => metaclock
    );
    lane3: sprite_lane port map(
        pclk => pclk, n_pclk => n_pclk, lane_select => lane_select(3),
        read_attribute_OBJ_RD_ATTR => read_attribute, read_x_OBJ_RD_X => read_x,
        read_a_OBJ_RD_A => read_a, read_b_OBJ_RD_B => read_b,
        start_ZH => start_of_line, visible_VIS => visible_VIS,
        pattern_T => pattern, object_bus_OB => object_bus_OB,
        enabled_EN => lane_enabled(3), pixel_ZCOL => lane_pixel(3),
        palette_ZCOL => lane_palette(3), in_front_ZPRIO => lane_in_front(3),
        metaclock => metaclock
    );
    lane4: sprite_lane port map(
        pclk => pclk, n_pclk => n_pclk, lane_select => lane_select(4),
        read_attribute_OBJ_RD_ATTR => read_attribute, read_x_OBJ_RD_X => read_x,
        read_a_OBJ_RD_A => read_a, read_b_OBJ_RD_B => read_b,
        start_ZH => start_of_line, visible_VIS => visible_VIS,
        pattern_T => pattern, object_bus_OB => object_bus_OB,
        enabled_EN => lane_enabled(4), pixel_ZCOL => lane_pixel(4),
        palette_ZCOL => lane_palette(4), in_front_ZPRIO => lane_in_front(4),
        metaclock => metaclock
    );
    lane5: sprite_lane port map(
        pclk => pclk, n_pclk => n_pclk, lane_select => lane_select(5),
        read_attribute_OBJ_RD_ATTR => read_attribute, read_x_OBJ_RD_X => read_x,
        read_a_OBJ_RD_A => read_a, read_b_OBJ_RD_B => read_b,
        start_ZH => start_of_line, visible_VIS => visible_VIS,
        pattern_T => pattern, object_bus_OB => object_bus_OB,
        enabled_EN => lane_enabled(5), pixel_ZCOL => lane_pixel(5),
        palette_ZCOL => lane_palette(5), in_front_ZPRIO => lane_in_front(5),
        metaclock => metaclock
    );
    lane6: sprite_lane port map(
        pclk => pclk, n_pclk => n_pclk, lane_select => lane_select(6),
        read_attribute_OBJ_RD_ATTR => read_attribute, read_x_OBJ_RD_X => read_x,
        read_a_OBJ_RD_A => read_a, read_b_OBJ_RD_B => read_b,
        start_ZH => start_of_line, visible_VIS => visible_VIS,
        pattern_T => pattern, object_bus_OB => object_bus_OB,
        enabled_EN => lane_enabled(6), pixel_ZCOL => lane_pixel(6),
        palette_ZCOL => lane_palette(6), in_front_ZPRIO => lane_in_front(6),
        metaclock => metaclock
    );
    lane7: sprite_lane port map(
        pclk => pclk, n_pclk => n_pclk, lane_select => lane_select(7),
        read_attribute_OBJ_RD_ATTR => read_attribute, read_x_OBJ_RD_X => read_x,
        read_a_OBJ_RD_A => read_a, read_b_OBJ_RD_B => read_b,
        start_ZH => start_of_line, visible_VIS => visible_VIS,
        pattern_T => pattern, object_bus_OB => object_bus_OB,
        enabled_EN => lane_enabled(7), pixel_ZCOL => lane_pixel(7),
        palette_ZCOL => lane_palette(7), in_front_ZPRIO => lane_in_front(7),
        metaclock => metaclock
    );

    --! Lane n wins if it has an opaque pixel and no lower lane wins
    priority: process(lane_enabled, lane_pixel, lane_palette, lane_in_front, clip_sprites_CLPO)
        variable lower_wins: std_ulogic;
        variable z: std_ulogic_vector(7 downto 0);
    begin
        lower_wins := '0';
        for n in 0 to 7 loop
            z(n) := lane_enabled(n) and (lane_pixel(n)(1) or lane_pixel(n)(0))
                and not clip_sprites_CLPO and not lower_wins;
            lower_wins := lower_wins or z(n);
        end loop;
        wins <= z;
        -- The multiplexer chain, lane 7 at the end
        winner_pixel <= "00";
        winner_palette <= last_palette;
        winner_in_front <= last_in_front;
        for n in 7 downto 0 loop
            if z(n) = '1' then
                winner_pixel <= lane_pixel(n);
                winner_palette <= lane_palette(n);
                winner_in_front <= lane_in_front(n);
            end if;
        end loop;
    end process;

    sprite_color_ZCOL <= winner_palette & winner_pixel;
    sprite_in_front_ZPRIO <= winner_in_front;
    sprite_zero_pixel_SPR0HIT <= sprite_zero_latch;
    read_attribute_OBJ_RD_ATTR <= read_attribute;
end architecture rtl;
