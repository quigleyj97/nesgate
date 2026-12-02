library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The sprite 0 hit flag, `$PPUSTATUS` bit 6
--! @details The flag is a set-reset flip-flop. `STRIKE` sets it during any
--! `/PCLK` in which all of these hold:
--!
--! - the background's pixel is opaque (@ref Ricoh_2C02_Signal_BGC bits 0-1
--!   aren't both 0),
--! - sprite 0's pixel is opaque (@ref Ricoh_2C02_Signal_SPR0HIT, from the
--!   object FIFO),
--! - sprite 0 is on this scanline (@ref Ricoh_2C02_Signal_SPR0_EV, from
--!   sprite evaluation), and
--! - the dot is in the visible part of the line (@ref Ricoh_2C02_Signal_VIS).
--!
--! Sprite priority doesn't come into it. @ref Ricoh_2C02_Signal_RESCL, at
--! the end of vertical blank, clears it, and wins over `STRIKE`. Reading
--! `$PPUSTATUS` doesn't clear it, so it catches at most one hit a frame.
--!
--! The clipping of the leftmost 8 pixels, and rendering being off, reach it
--! through its inputs: the background unit then outputs a transparent
--! pixel, and the FIFO no opaque sprite 0.
--!
--! While the CPU reads `$PPUSTATUS` (@ref Ricoh_2C02_Signal_R2), the flag drives
--! bit 6 of @ref Ricoh_2C02_DB. The flip-flop is sampled on the
--! @ref metaclock.
entity sprite_zero_hit is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK": `STRIKE` only fires while it's low
        pclk: in std_ulogic;
        --! Bits 0-1 of @ref Ricoh_2C02_Signal_BGC, the background's pattern
        background_color_BGC: in std_ulogic_vector(1 downto 0);
        --! @ref Ricoh_2C02_Signal_SPR0HIT: sprite 0's pixel is opaque
        sprite_zero_opaque_SPR0HIT: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_SPR0_EV: sprite 0 is on this scanline
        sprite_zero_on_line_SPR0_EV: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_VIS: the visible part of the line
        visible_VIS: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_RESCL: clears the flag
        vblank_clear_RESCL: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_R2: the CPU is reading `$PPUSTATUS`
        read_R2: in std_ulogic;
        --! @ref Ricoh_2C02_DB: bit 6 is the flag while reading `$PPUSTATUS`. All
        --! ones otherwise.
        bus_DB_out: out std_ulogic_vector(7 downto 0);
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity sprite_zero_hit;

architecture rtl of sprite_zero_hit is
    --! `STRIKE`: sprite 0 hit the background this dot
    signal STRIKE: std_ulogic;
    --! The flag
    signal hit: std_ulogic := '0';
begin
    STRIKE <= not pclk and (background_color_BGC(0) or background_color_BGC(1))
        and sprite_zero_opaque_SPR0HIT and sprite_zero_on_line_SPR0_EV and visible_VIS;

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if vblank_clear_RESCL = '1' then
                hit <= '0';
            elsif STRIKE = '1' then
                hit <= '1';
            end if;
        end if;
    end process;

    bus_DB_out <= "1" & hit & "111111" when read_R2 = '1' else (others => '1');
end architecture rtl;
