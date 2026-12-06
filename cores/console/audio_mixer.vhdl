library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

--! @file
--! @brief Mixes the APU's channels into one audio level, filtered as the
--! NES's audio output is
--! @details The 2A03 turns its channels into sound with two DACs on the die:
--! one for the squares (`AUD1`), one for the triangle, noise and DMC
--! (`AUD2`), which the motherboard mixes and filters on the way to the AV
--! jack. Neither is digital, so for digital audio (such as HDMI), this
--! entity stands in for them, the way @ref ntsc_palette stands in for a TV.
--!
--! **Mixing.** The DACs aren't linear: each channel's level pulls the
--! output less the more the others pull. This uses NESdev's lookup tables
--! for them (the APU Mixer page), which are within a few percent of its
--! exact formula:
--!
--! - squares: `95.52 / (8128 / (SQA + SQB) + 100)`
--! - triangle, noise and DMC: `163.67 / (24329 / (3 TRI + 2 RND + DMC) + 100)`
--!
--! and adds them. With every channel at its maximum, that's 0.99998, so the
--! level (`mix`) is the sum times 32767, from 0 to 32766. It's registered on
--! the @ref metaclock, which keeps the tables' lookups and the filters'
--! adders apart.
--!
--! **Filters.** The NES's output stage (NESdev's APU Mixer page) is a
--! first-order high-pass filter at 90 Hz, another at 440 Hz, and a
--! first-order low-pass filter at 14 kHz. They take the level's DC offset
--! away, so silence is 0, and the low-pass removes much of what a digital
--! output sampled at 48 kHz would otherwise alias. Each is the usual digital
--! version, updated once a `CLK` cycle (on its rising edge, seen on the
--! @ref metaclock), so they don't depend on how many metaclocks there are
--! in one:
--!
--! - a low-pass filter's output `y` moves a fraction `a` of the way to its
--!   input `x` each update: `y += a (x - y)`, where `a = 1 - exp(-2 pi f /
--!   f_CLK)` for a cutoff `f`;
--! - a high-pass filter's output is its input less a low-pass filter's.
--!
--! Each `a` is a sum of two powers of two, so that the filters need only
--! shifts and adds. At the NTSC `CLK`, 21.477 MHz, the cutoffs come out:
--!
--! | Filter | `a` | Cutoff |
--! |---|---|---|
--! | High-pass, 90 Hz | 2^-15 - 2^-18 | 91.3 Hz |
--! | High-pass, 440 Hz | 2^-13 + 2^-17 | 443.4 Hz |
--! | Low-pass, 14 kHz | 2^-8 + 2^-13 | 13.80 kHz |
--!
--! The filters work on the level with 20 more bits of fraction. Each
--! high-pass's output is registered for the next filter, so the output is
--! three `CLK` cycles and a metaclock behind the channels.
--!
--! **Output.** `audio_level` is the low-pass filter's output, rounded to a
--! whole step of the level and limited to 16 bits, two's complement. A
--! high-pass filter lets a step through, then brings its output back
--! towards 0, so its output can swing either way by as much as its input
--! does: the first from -32766 to 32766, and the second, in the worst case,
--! twice as far. A swing past 16 bits is clipped, which takes a whole
--! channel stepping from its top to its bottom and back as fast as the
--! filters can follow.
--!
--! The Famicom's output stage is different: it has no 440 Hz filter, and
--! its other high-pass is at 37 Hz.
entity audio_mixer is
    port(
        --! @ref metaclock: at least one cycle per half of `CLK`
        metaclock: in std_ulogic;
        --! The master clock
        clock_CLK: in std_ulogic;
        --! Square 0's output (`SQA`)
        output_SQA: in std_ulogic_vector(3 downto 0);
        --! Square 1's output (`SQB`)
        output_SQB: in std_ulogic_vector(3 downto 0);
        --! The triangle's output (`TRI`)
        output_TRI: in std_ulogic_vector(3 downto 0);
        --! The noise channel's output (`RND`)
        output_RND: in std_ulogic_vector(3 downto 0);
        --! The DMC's output
        output_DMC: in std_ulogic_vector(6 downto 0);
        --! The audio level, two's complement
        audio_level: out std_ulogic_vector(15 downto 0)
    );
end entity audio_mixer;

architecture rtl of audio_mixer is
    --! The level with every channel at its maximum
    constant FULL_SCALE: real := 32767.0;

    type levels_t is array(natural range <>) of natural;

    --! The squares' table, by `SQA + SQB`
    function pulse_levels return levels_t is
        variable levels: levels_t(0 to 30);
    begin
        levels(0) := 0;
        for n in 1 to 30 loop
            levels(n) := integer(FULL_SCALE * 95.52 / (8128.0 / real(n) + 100.0));
        end loop;
        return levels;
    end function;

    --! The triangle, noise and DMC's table, by `3 TRI + 2 RND + DMC`
    function tnd_levels return levels_t is
        variable levels: levels_t(0 to 202);
    begin
        levels(0) := 0;
        for n in 1 to 202 loop
            levels(n) := integer(FULL_SCALE * 163.67 / (24329.0 / real(n) + 100.0));
        end loop;
        return levels;
    end function;

    constant PULSE: levels_t(0 to 30) := pulse_levels;
    constant TND: levels_t(0 to 202) := tnd_levels;

    --! The filters' fraction bits
    constant FRACTION: natural := 20;
    --! Wide enough for the level and its fraction, the high-pass filters'
    --! swings both ways, and the differences between them
    subtype filter_t is signed(39 downto 0);
    --! The output's range, as filter values. GHDL's synthesis zero-extends a
    --! negative integer operand to a vector wider than 32 bits (`rounded <
    --! -32768` compares with +16744448), though simulation doesn't, so the
    --! limits are converted explicitly.
    constant LEVEL_MAX: filter_t := to_signed(32767, filter_t'length);
    constant LEVEL_MIN: filter_t := to_signed(-32768, filter_t'length);

    --! The mixed level, from 0 to 32766
    signal mix: natural range 0 to 65535 := 0;
    --! The triangle, noise and DMC's table index
    signal tnd_index: unsigned(7 downto 0);
    --! `CLK` as of the last metaclock, to see its rising edge
    signal clock_previous: std_ulogic := '0';

    --! The 90 Hz high-pass filter's low-pass state, and its output
    signal high_pass_1_state: filter_t := (others => '0');
    signal high_pass_1: filter_t := (others => '0');
    --! The 440 Hz high-pass filter's low-pass state, and its output
    signal high_pass_2_state: filter_t := (others => '0');
    signal high_pass_2: filter_t := (others => '0');
    --! The 14 kHz low-pass filter's output
    signal low_pass: filter_t := (others => '0');
begin
    -- 3 TRI + 2 RND + DMC, as shifts and adds
    tnd_index <= unsigned("000" & output_TRI & '0') + unsigned("0000" & output_TRI)
               + unsigned("000" & output_RND & '0') + unsigned('0' & output_DMC);

    mixer: process(metaclock)
    begin
        if rising_edge(metaclock) then
            mix <= PULSE(to_integer(unsigned(output_SQA)) + to_integer(unsigned(output_SQB)))
                 + TND(to_integer(tnd_index));
        end if;
    end process mixer;

    filters: process(metaclock)
        variable level: filter_t;
        variable difference: filter_t;
    begin
        if rising_edge(metaclock) then
            clock_previous <= clock_CLK;
            if clock_CLK = '1' and clock_previous = '0' then
                level := shift_left(to_signed(mix, filter_t'length), FRACTION);

                difference := level - high_pass_1_state;
                high_pass_1 <= difference;
                high_pass_1_state <= high_pass_1_state + shift_right(difference, 15) - shift_right(difference, 18);

                difference := high_pass_1 - high_pass_2_state;
                high_pass_2 <= difference;
                high_pass_2_state <= high_pass_2_state + shift_right(difference, 13) + shift_right(difference, 17);

                difference := high_pass_2 - low_pass;
                low_pass <= low_pass + shift_right(difference, 8) + shift_right(difference, 13);
            end if;
        end if;
    end process filters;

    output: process(low_pass)
        variable rounded: filter_t;
    begin
        rounded := shift_right(low_pass + shift_left(to_signed(1, filter_t'length), FRACTION - 1), FRACTION);
        if rounded > LEVEL_MAX then
            audio_level <= std_ulogic_vector(to_signed(32767, 16));
        elsif rounded < LEVEL_MIN then
            audio_level <= std_ulogic_vector(to_signed(-32768, 16));
        else
            audio_level <= std_ulogic_vector(resize(rounded, 16));
        end if;
    end process output;
end architecture rtl;
