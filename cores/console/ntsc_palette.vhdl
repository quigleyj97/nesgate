library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;

--! @file
--! @brief The RGB colour of each of the 2C02's 64 colours, decoded from its
--! composite signal
--! @details The 2C02 makes composite video, not RGB, so an RGB colour for
--! each of its colours has to be decoded from the signal, as a TV does.
--! There's no one right palette (NESdev's palette page lists many), so this
--! one is computed, when the design is elaborated, from the DAC levels in
--! @ref video_generator (NESdev's measured voltages):
--!
--! - A colour `$LH` (luma `L`, hue `H`) switches between luma `L`'s low and
--!   high levels, high for 6 of the 12 half `CLK`s of each subcarrier cycle.
--!   Hue `$x0` stays on the high level and `$xD` on the low level, and
--!   `$xE` and `$xF` are black.
--! - Levels are scaled so that black (the blanking level, 0.312 V) is 0 and
--!   white (1.100 V) is 1.
--! - Luma (Y) is the signal's average, the middle of the two levels.
--! - Chroma is the square wave's fundamental, as a TV's chroma demodulator
--!   sees it over the 12 half `CLK`s: `(high - low) / (6 sin 15 deg)`. Its
--!   phase is measured from the colour burst, which is hue 8 (see
--!   @ref video_generator) and sits at 180 degrees, on the -U axis. Each hue
--!   is a half `CLK` (30 degrees) ahead of the one before it, so hue `H` is
--!   at 180 + 30 (`H` - 8) degrees.
--! - Y, U and V go to RGB by BT.601, and are clipped to 0-1. NTSC's gamma and
--!   sRGB's are close enough that the values are used as they are.
--!
--! Emphasis (`$PPUMASK` bits 5-7) isn't applied: the 2C02 core doesn't put
--! those bits out (see @ref frame_capture).
entity ntsc_palette is
    port(
        --! The 2C02's colour (`pixel_color`): luma in bits 5-4, hue in 3-0
        color: in std_ulogic_vector(5 downto 0);
        --! Its RGB colour: red in bits 23-16, green in 15-8, blue in 7-0
        rgb: out std_ulogic_vector(23 downto 0)
    );
end entity ntsc_palette;

architecture rtl of ntsc_palette is
    type levels_t is array(0 to 3) of real;
    --! Each luma's low level, in volts (`L2`, `L3`, `L5` and `L8`)
    constant LOW_LEVELS: levels_t := (0.228, 0.312, 0.552, 0.880);
    --! Each luma's high level (`L6`, `L7`, `L9` and `L9`)
    constant HIGH_LEVELS: levels_t := (0.616, 0.840, 1.100, 1.100);
    --! The blanking level, which is black (`L3`)
    constant BLACK_LEVEL: real := 0.312;
    --! White, luma 2 and 3's high level (`L9`)
    constant WHITE_LEVEL: real := 1.100;
    --! The colour burst's hue
    constant BURST_HUE: natural := 8;

    type palette_t is array(0 to 63) of std_ulogic_vector(23 downto 0);

    --! One RGB channel, clipped to 0-1, as a byte
    function to_byte(value: real) return std_ulogic_vector is
    begin
        return std_ulogic_vector(to_unsigned(integer(round(255.0 * realmin(1.0, realmax(0.0, value)))), 8));
    end function;

    function make_palette return palette_t is
        variable palette: palette_t;
        variable luma, hue: natural;
        variable low, high: real;
        variable y, amplitude, angle, u, v: real;
    begin
        for color in 0 to 63 loop
            luma := color / 16;
            hue := color mod 16;
            low := LOW_LEVELS(luma);
            high := HIGH_LEVELS(luma);
            if hue = 0 then
                low := high;
            elsif hue = 13 then
                high := low;
            elsif hue >= 14 then
                low := BLACK_LEVEL;
                high := BLACK_LEVEL;
            end if;
            y := ((low + high) / 2.0 - BLACK_LEVEL) / (WHITE_LEVEL - BLACK_LEVEL);
            amplitude := (high - low) / (6.0 * sin(MATH_PI / 12.0)) / (WHITE_LEVEL - BLACK_LEVEL);
            angle := MATH_PI + (real(hue) - real(BURST_HUE)) * MATH_PI / 6.0;
            u := amplitude * cos(angle);
            v := amplitude * sin(angle);
            palette(color) := to_byte(y + 1.13983 * v)
                & to_byte(y - 0.39465 * u - 0.58060 * v)
                & to_byte(y + 2.03211 * u);
        end loop;
        return palette;
    end function;

    constant PALETTE: palette_t := make_palette;
begin
    rgb <= PALETTE(to_integer(unsigned(color)));
end architecture rtl;
