library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief One of the @ref object_fifo "object FIFO"'s eight lanes: a sprite's
--! row on the current line
--! @details During the sprite fetches, a lane is loaded with one sprite from
--! the temp OAM: its palette and priority, its X position, and the two
--! pattern bytes of its row. Then, while the line is drawn, it counts down
--! the X position, and once it gets to 0 shifts out one pixel a dot. It has
--! three parts:
--!
--! - **Lane control.** The lane is picked by `lane_select`, latched during
--!   `/PCLK`, and the byte to load by the @ref Ricoh_2C02_Signal_OBJ_RD_ATTR
--!   "OBJ_RD" signals, which load it during PCLK. The palette (attribute bits
--!   0-1) and priority (bit 5) go through two latches, the second open
--!   during `/PCLK`.
--! - **The down counter**, 8 bits, loaded with the X position. At the start
--!   of the line (`start_ZH`, from @ref Ricoh_2C02_Signal_Z_HPOS) a
--!   flip-flop starts it counting, one step a `/PCLK`, and it stops when the
--!   counter gets to 0. From the next `/PCLK` on the lane is enabled (its
--!   `#EN`), for the rest of the visible part of the line
--!   (@ref Ricoh_2C02_Signal_VIS). With an X position of 0 it never starts,
--!   and is enabled from the first dot. Each counter bit is a dynamic node
--!   plus a latch, like the sprite evaluation's counters, and the carry into
--!   bit 5 is a NOR of bits 0-4, which is the same as the ripple's.
--! - **The paired shift register**, 8 stages for each of the pattern's two
--!   bit planes. Each stage is a dynamic node, loaded from the pattern
--!   (`pattern_T`, from the H inversion) or shifted from the stage before
--!   during PCLK, and an output latch, open during `/PCLK`. While the lane is
--!   enabled, it shifts every PCLK, and shifts in transparent pixels behind
--!   the sprite. The die keeps the pixels inverted, so its transparent pixel
--!   is all ones.
--!
--! The first pixel out is bit 7 of `pattern_T`.
--!
--! Every latch is sampled on the @ref metaclock while its enable is high.
entity sprite_lane is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! This lane is the one being loaded (from the lane decoder, on H3''-H5'')
        lane_select: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBJ_RD_ATTR: load the attributes
        read_attribute_OBJ_RD_ATTR: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBJ_RD_ATTR "OBJ_RD_X": load the X position
        read_x_OBJ_RD_X: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBJ_RD_ATTR "OBJ_RD_A": load bit plane 0
        read_a_OBJ_RD_A: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBJ_RD_ATTR "OBJ_RD_B": load bit plane 1
        read_b_OBJ_RD_B: in std_ulogic;
        --! The start of the line: @ref Ricoh_2C02_Signal_Z_HPOS, delayed
        start_ZH: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_VIS
        visible_VIS: in std_ulogic;
        --! The pattern byte to load (the die's `/T0`-`/T7`, inverted)
        pattern_T: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_OB
        object_bus_OB: in std_ulogic_vector(7 downto 0);
        --! The lane is shifting out its pixels (the die's `#EN`, inverted)
        enabled_EN: out std_ulogic;
        --! The current pixel (the die's `/ZCOL0`-`/ZCOL1`, inverted)
        pixel_ZCOL: out std_ulogic_vector(1 downto 0);
        --! The palette (`ZCOL2`-`ZCOL3`)
        palette_ZCOL: out std_ulogic_vector(1 downto 0);
        --! The sprite is in front of the background (the die's `/ZPRIO`,
        --! inverted)
        in_front_ZPRIO: out std_ulogic;
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity sprite_lane;

architecture rtl of sprite_lane is
    -- #region Lane control
    signal select_latch: std_ulogic := '0';
    signal load_attributes: std_ulogic;
    --! Attribute bits 0, 1 and 5, in their first latches
    signal attributes_in: std_ulogic_vector(2 downto 0) := (others => '0');
    --! ... and their second
    signal attributes: std_ulogic_vector(2 downto 0) := (others => '0');
    signal load_x: std_ulogic;
    signal load_a: std_ulogic;
    signal load_b: std_ulogic;
    signal shift: std_ulogic;
    -- #endregion

    -- #region Down counter
    --! The counter is counting down
    signal counting: std_ulogic := '0';
    --! The lane's `#EN` latch, inverted
    signal enabled: std_ulogic := '0';
    signal step: std_ulogic;
    --! Refresh the counter: it isn't loading or stepping (`UPD`)
    signal refresh: std_ulogic;
    signal count: std_ulogic_vector(7 downto 0) := (others => '0');
    --! Each bit after a step, latched while refreshing
    signal count_next: std_ulogic_vector(7 downto 0) := (others => '0');
    signal borrows: std_ulogic_vector(7 downto 0);
    --! The counter is at 0: the carry out of bit 7
    signal count_done: std_ulogic;
    -- #endregion

    -- #region Paired shift register, inverted like the die's
    --! The stages' dynamic nodes, stage 0 being the output
    signal plane0_nodes: std_ulogic_vector(7 downto 0) := (others => '1');
    signal plane1_nodes: std_ulogic_vector(7 downto 0) := (others => '1');
    --! The stages' output latches
    signal plane0_out: std_ulogic_vector(7 downto 0) := (others => '1');
    signal plane1_out: std_ulogic_vector(7 downto 0) := (others => '1');
    -- #endregion
begin
    load_attributes <= not n_pclk and select_latch and read_attribute_OBJ_RD_ATTR;
    load_x <= not n_pclk and select_latch and read_x_OBJ_RD_X;
    load_a <= not n_pclk and select_latch and read_a_OBJ_RD_A;
    load_b <= not n_pclk and select_latch and read_b_OBJ_RD_B;
    shift <= not n_pclk and enabled;

    borrow_chain: process(count)
        variable borrow: std_ulogic;
    begin
        borrow := '1';
        for i in 0 to 7 loop
            borrows(i) <= borrow;
            borrow := borrow and not count(i);
        end loop;
        count_done <= borrow;
    end process;

    step <= not pclk and counting;
    refresh <= load_x nor step;

    process(metaclock)
        begin
        if rising_edge(metaclock) then
            -- Lane control
            if n_pclk = '1' then
                select_latch <= lane_select;
                attributes <= attributes_in;
            end if;
            if load_attributes = '1' then
                attributes_in <= object_bus_OB(5) & object_bus_OB(1 downto 0);
            end if;

            -- Down counter
            if refresh = '1' then
                for i in 0 to 7 loop
                    if borrows(i) = '1' then
                        count_next(i) <= not count(i);
                    else
                        count_next(i) <= count(i);
                    end if;
                end loop;
            elsif step = '1' then
                count <= count_next;
            elsif load_x = '1' then
                count <= object_bus_OB;
            end if;
            -- The counting flip-flop: set at the start of the line unless
            -- the counter is already at 0, cleared once it is
            if (pclk and count_done) = '1' then
                counting <= '0';
            elsif (not n_pclk and start_ZH and not count_done) = '1' then
                counting <= '1';
            end if;
            if n_pclk = '1' then
                enabled <= not counting and visible_VIS;
            end if;

            -- Paired shift register: stage k loads bit 7 - k, and the last
            -- stage shifts in a transparent pixel
            if shift = '1' then
                plane0_nodes <= '1' & plane0_out(7 downto 1);
                plane1_nodes <= '1' & plane1_out(7 downto 1);
            else
                for k in 0 to 7 loop
                    if load_a = '1' then
                        plane0_nodes(k) <= not pattern_T(7 - k);
                    end if;
                    if load_b = '1' then
                        plane1_nodes(k) <= not pattern_T(7 - k);
                    end if;
                end loop;
            end if;
            if n_pclk = '1' then
                plane0_out <= plane0_nodes;
                plane1_out <= plane1_nodes;
            end if;
        end if;
    end process;

    enabled_EN <= enabled;
    pixel_ZCOL <= not (plane1_out(0) & plane0_out(0));
    palette_ZCOL <= attributes(1 downto 0);
    in_front_ZPRIO <= not attributes(2);
end architecture rtl;
