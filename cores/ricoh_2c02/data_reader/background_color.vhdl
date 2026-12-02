library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

--! @file
--! @brief The background color: the shift registers that turn the fetched
--! pattern and attribute bytes into a background pixel every dot
--! @details Each of the four bits of a background pixel, BGC0-BGC3, has an
--! 8-bit shift register holding the next 8 pixels, and a fine X multiplexer
--! that picks one of them:
--!
--! - BGC0 and BGC1, the pattern bits. Each has a second shift register, which
--!   holds the next tile's row and feeds the first one a bit at a time. The
--!   pattern low byte (@ref Ricoh_2C02_Signal_F_TA) waits in a latch, and
--!   both bytes load into their second registers together at the end of the
--!   pattern high fetch (@ref Ricoh_2C02_Signal_F_TB), dots 8, 16, ... The
--!   bytes go in reversed, since the leftmost pixel, bit 7, has to come out
--!   first.
--! - BGC2 and BGC3, the palette bits. The attribute byte
--!   (@ref Ricoh_2C02_Signal_F_AT) waits in latches, and a multiplexer picks
--!   the tile's quadrant from coarse X bit 1 and coarse Y bit 1. The result
--!   loads into a one-bit register with the pattern bytes, which feeds the
--!   shift register the same bit for the whole tile.
--!
--! **Control.** The registers shift during `/PCLK` while
--! @ref Ricoh_2C02_Signal_FO is high (dots 1-256 and 321-336), except that
--! the registers holding the next tile load instead of shifting on their load
--! dot. Every cell's output latch takes its node during PCLK, so a shift
--! moves each bit exactly one place.
--!
--! **Fine X.** The first shift registers hold the last 8 pixels shifted in,
--! the oldest in bit 0. @ref Ricoh_2C02_Signal_FH picks bit FH: with FH at
--! 0 the oldest pixel shows, and each step of fine X shows the pixel one
--! further along.
--!
--! **Output.** The picked bits go through a latch in each phase, and then a
--! NOR with @ref Ricoh_2C02_Signal_CLPB, which clears the pixel to 0
--! (transparent) outside the picture, while the background is disabled, or
--! in the leftmost 8 pixels when they're clipped.
--!
--! The die keeps BGC0, BGC2 and BGC3 inverted on their way through, and
--! their shift registers shift in ones, which are zeros once inverted; BGC1's
--! shifts in ones, uninverted. Neither matters while rendering, since a tile
--! loads every 8 dots.
--!
--! Every latch is sampled on the @ref metaclock while its enable is high.
entity background_color is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_DD "H0''"
        h0_delayed_H0_DD: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_F_TA
        fetch_tile_a_F_TA: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_F_TB
        fetch_tile_b_F_TB: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_FO
        fetch_region_FO: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_F_AT
        fetch_attribute_F_AT: in std_ulogic;
        --! Coarse X (@ref Ricoh_2C02_Signal_THO). Only bit 1 is used.
        tile_h_THO: in std_ulogic_vector(4 downto 0);
        --! Coarse Y (@ref Ricoh_2C02_Signal_TVO). Only bit 1 is used.
        tile_v_TVO: in std_ulogic_vector(4 downto 0);
        --! Fine X (@ref Ricoh_2C02_Signal_FH)
        fine_h_FH: in std_ulogic_vector(2 downto 0);
        --! @ref Ricoh_2C02_PD
        bus_PD_in: in std_ulogic_vector(7 downto 0);
        --! Clip the background (@ref Ricoh_2C02_Signal_CLPB)
        clip_background_CLPB: in std_ulogic;
        --! The background pixel (@ref Ricoh_2C02_Signal_BGC): bits 0-1 from
        --! the pattern, 2-3 from the attribute
        background_color_BGC: out std_ulogic_vector(3 downto 0);
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity background_color;

architecture rtl of background_color is
    type planes_t is array(0 to 3) of std_ulogic_vector(7 downto 0);

    -- #region Control
    signal latch_pattern_PD_SR: std_ulogic;
    signal load_SRLOAD: std_ulogic;
    signal step_STEP: std_ulogic;
    signal step_STEP2: std_ulogic;
    signal next_NEXTS: std_ulogic;
    signal latch_attribute_PD_SEL: std_ulogic;
    --! F_AT and coarse X bit 1, latched during PCLK
    signal fetched_attribute: std_ulogic := '0';
    signal tile_h1_H01: std_ulogic := '0';
    -- #endregion

    --! The pattern low byte, waiting (inverted) for the load
    signal pattern_a: std_ulogic_vector(7 downto 0) := (others => '1');
    --! The attribute byte, waiting (inverted)
    signal attribute_byte: std_ulogic_vector(7 downto 0) := (others => '1');
    --! The pattern bytes as loaded: reversed, plane A inverted
    signal next_tile: planes_t;

    --! The second shift registers, holding the next tile: BGC0 and BGC1's
    --! 8-bit ones, and BGC2 and BGC3's one-bit ones (bit 0). Each cell has a
    --! node and an output latch.
    signal next_nodes: planes_t := (others => (others => '1'));
    signal next_outputs: planes_t := (others => (others => '1'));
    --! The first shift registers, holding the next 8 pixels
    signal nodes: planes_t := (others => (others => '1'));
    signal outputs: planes_t := (others => (others => '1'));

    --! The picked pixel, true, latched during `/PCLK`, then during PCLK
    signal picked: std_ulogic_vector(3 downto 0);
    signal pixel_1: std_ulogic_vector(3 downto 0) := (others => '0');
    signal pixel_2: std_ulogic_vector(3 downto 0) := (others => '0');
    --! CLPB, latched during PCLK
    signal clip: std_ulogic := '1';
begin
    -- #region Control
    latch_pattern_PD_SR <= fetch_tile_a_F_TA and h0_delayed_H0_DD and n_pclk;
    load_SRLOAD <= fetch_tile_b_F_TB and h0_delayed_H0_DD and n_pclk;
    step_STEP <= n_pclk and fetch_region_FO and not (fetch_tile_b_F_TB and h0_delayed_H0_DD);
    step_STEP2 <= n_pclk and fetch_region_FO;
    next_NEXTS <= pclk and not step_STEP and not step_STEP2;
    latch_attribute_PD_SEL <= fetched_attribute and h0_delayed_H0_DD and n_pclk;
    -- #endregion

    loads: process(pattern_a, bus_PD_in, attribute_byte, tile_v_TVO, tile_h1_H01)
        variable select_quadrant: natural range 0 to 3;
        --! The attribute bits for the tile's quadrant (inverted)
        variable quadrant: std_ulogic_vector(1 downto 0);
    begin
        for k in 0 to 7 loop
            next_tile(0)(k) <= pattern_a(7 - k);
            next_tile(1)(k) <= bus_PD_in(7 - k);
        end loop;
        if tile_v_TVO(1) = '1' then
            if tile_h1_H01 = '1' then
                select_quadrant := 3;
            else
                select_quadrant := 2;
            end if;
        elsif tile_h1_H01 = '1' then
            select_quadrant := 1;
        else
            select_quadrant := 0;
        end if;
        quadrant(0) := attribute_byte(2 * select_quadrant);
        quadrant(1) := attribute_byte(2 * select_quadrant + 1);
        next_tile(2) <= (others => quadrant(0));
        next_tile(3) <= (others => quadrant(1));
    end process;

    registers: process(metaclock)
    begin
        if rising_edge(metaclock) then
            if pclk = '1' then
                fetched_attribute <= fetch_attribute_F_AT;
                tile_h1_H01 <= tile_h_THO(1);
            end if;
            if latch_pattern_PD_SR = '1' then
                pattern_a <= not bus_PD_in;
            end if;
            if latch_attribute_PD_SEL = '1' then
                attribute_byte <= not bus_PD_in;
            end if;

            for plane in 0 to 3 loop
                -- The next tile's registers. BGC2 and BGC3's are one bit, which
                -- loads but never shifts.
                if load_SRLOAD = '1' then
                    next_nodes(plane) <= next_tile(plane);
                elsif step_STEP = '1' and plane < 2 then
                    next_nodes(plane) <= '1' & next_outputs(plane)(7 downto 1);
                end if;
                if next_NEXTS = '1' then
                    next_outputs(plane) <= next_nodes(plane);
                end if;

                -- The pixel registers, fed from the next tile's bit 0
                if step_STEP2 = '1' then
                    nodes(plane) <= next_outputs(plane)(0) & outputs(plane)(7 downto 1);
                end if;
                if next_NEXTS = '1' then
                    outputs(plane) <= nodes(plane);
                end if;
            end loop;

            if n_pclk = '1' then
                pixel_1 <= picked;
            end if;
            if pclk = '1' then
                pixel_2 <= pixel_1;
                clip <= clip_background_CLPB;
            end if;
        end if;
    end process;

    -- The fine X multiplexers, undoing the inversions
    picked(0) <= not outputs(0)(to_integer(unsigned(fine_h_FH)));
    picked(1) <= outputs(1)(to_integer(unsigned(fine_h_FH)));
    picked(2) <= not outputs(2)(to_integer(unsigned(fine_h_FH)));
    picked(3) <= not outputs(3)(to_integer(unsigned(fine_h_FH)));

    background_color_BGC <= pixel_2 when clip = '0' else (others => '0');
end architecture rtl;
