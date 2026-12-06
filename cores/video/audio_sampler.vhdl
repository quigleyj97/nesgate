--! @file audio_sampler.vhdl
--! @brief Samples an audio level from its own clock domain at the HDMI
--! audio sample rate, averaging it over each sample
--! @details Takes a stereo audio level that changes on its own clock (a
--! source's output, much faster than the sample rate), and makes PCM
--! samples of it at `audio_sample_rate`, in the pixel clock domain, for the
--! @ref packet_scheduler.
--!
--! **Clock domain crossing.** The audio clock domain holds a copy of the
--! level and toggles `request`; the pixel clock domain synchronizes
--! `request` through two registers, takes the copy when it sees it change,
--! and answers by setting `acknowledge` to match. The audio clock domain
--! synchronizes `acknowledge` the same way, and once it matches `request`,
--! takes a new copy. Each copy is held still from before `request` changes
--! until after the pixel clock domain has taken it, so the two clocks can
--! be any frequencies, with no relation between them. A round trip is about
--! three cycles of each clock, so the pixel clock domain's level is never
--! more than that old.
--!
--! **Sample rate.** The pixel clock domain makes the sample rate with a
--! phase accumulator: each pixel clock adds `audio_sample_rate` to a count
--! of `pixel_clock_frequency`, and a sample is due each time it wraps. So
--! samples are `pixel_clock_frequency` / `audio_sample_rate` pixel clocks
--! apart on average, rounded down or up each time, and in step with the
--! pixel clock, which is what HDMI's Audio Clock Regeneration describes
--! (see @ref packet_scheduler). 48 kHz from 25 MHz is 520 or 521 pixel
--! clocks.
--!
--! **Averaging.** Each sample is the average of the level over the pixel
--! clocks of a window that starts on the pixel clock edge where the sample
--! before it was due: the largest power of two that fits between two
--! samples (512 pixel clocks for 48 kHz from 25 MHz), so dividing is a
--! shift (rounding down). That's a box filter, which removes most of what
--! the source makes above the sample rate before it's sampled, and would
--! otherwise alias.
--!
--! `sample_valid` is high for one pixel clock with each new sample on
--! `sample_left` and `sample_right`. Levels and samples are two's
--! complement.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity audio_sampler is
    generic (
        --! The pixel clock's frequency, in Hz
        pixel_clock_frequency: positive := 25_000_000;
        --! The sample rate, in Hz
        audio_sample_rate: positive := 48_000
    );
    port (
        --! The audio level's clock
        audio_clock: in std_ulogic;
        --! The left channel's level, on `audio_clock`
        audio_left: in std_ulogic_vector(15 downto 0);
        --! The right channel's level, on `audio_clock`
        audio_right: in std_ulogic_vector(15 downto 0);
        --! The pixel clock
        pixel_clock: in std_ulogic;
        --! High for one pixel clock with each new sample
        sample_valid: out std_ulogic := '0';
        --! The left channel's sample
        sample_left: out std_ulogic_vector(15 downto 0) := (others => '0');
        --! The right channel's sample
        sample_right: out std_ulogic_vector(15 downto 0) := (others => '0')
    );
end audio_sampler;

architecture rtl of audio_sampler is
    --! The log2 of the averaging window: the largest power of two pixel
    --! clocks that fits in the shortest time between samples
    function floor_log2(pixel_clocks: positive) return natural is
        variable bits: natural := 0;
    begin
        while 2 ** (bits + 1) <= pixel_clocks loop
            bits := bits + 1;
        end loop;
        return bits;
    end function;
    constant WINDOW_BITS: natural := floor_log2(pixel_clock_frequency / audio_sample_rate);
    constant WINDOW: positive := 2 ** WINDOW_BITS;

    -- #region Audio clock domain
    --! Toggled with each new copy of the level
    signal request: std_ulogic := '0';
    --! The copy of the level for the pixel clock domain
    signal held_left: std_ulogic_vector(15 downto 0) := (others => '0');
    signal held_right: std_ulogic_vector(15 downto 0) := (others => '0');
    --! `acknowledge`, synchronized: bit 1 samples it, bit 0 is the result
    signal acknowledge_sync: std_ulogic_vector(1 downto 0) := (others => '0');
    -- #endregion

    -- #region Pixel clock domain
    --! `request`, synchronized: bit 1 samples it, bit 0 is the result
    signal request_sync: std_ulogic_vector(1 downto 0) := (others => '0');
    --! Set to `request` once the copy has been taken
    signal acknowledge: std_ulogic := '0';
    --! The level, as of the last copy
    signal level_left: signed(15 downto 0) := (others => '0');
    signal level_right: signed(15 downto 0) := (others => '0');
    --! Counts `audio_sample_rate` per pixel clock, wrapping at
    --! `pixel_clock_frequency` when a sample is due
    signal phase: natural range 0 to pixel_clock_frequency - 1 := 0;
    --! The window's sums so far, and how many levels are in them
    signal sum_left: signed(15 + WINDOW_BITS downto 0) := (others => '0');
    signal sum_right: signed(15 + WINDOW_BITS downto 0) := (others => '0');
    signal window_count: natural range 0 to WINDOW := 0;
    -- #endregion
begin
    copy: process(audio_clock)
    begin
        if rising_edge(audio_clock) then
            acknowledge_sync <= acknowledge & acknowledge_sync(1);
            if acknowledge_sync(0) = request then
                held_left <= audio_left;
                held_right <= audio_right;
                request <= not request;
            end if;
        end if;
    end process copy;

    take: process(pixel_clock)
    begin
        if rising_edge(pixel_clock) then
            request_sync <= request & request_sync(1);
            if request_sync(0) /= acknowledge then
                level_left <= signed(held_left);
                level_right <= signed(held_right);
                acknowledge <= request_sync(0);
            end if;
        end if;
    end process take;

    average: process(pixel_clock)
    begin
        if rising_edge(pixel_clock) then
            if phase >= pixel_clock_frequency - audio_sample_rate then
                phase <= phase + audio_sample_rate - pixel_clock_frequency;
                -- The window is complete: divide by its length, and start
                -- the next with this pixel clock's level
                sample_valid <= '1';
                sample_left <= std_ulogic_vector(sum_left(15 + WINDOW_BITS downto WINDOW_BITS));
                sample_right <= std_ulogic_vector(sum_right(15 + WINDOW_BITS downto WINDOW_BITS));
                sum_left <= resize(level_left, sum_left'length);
                sum_right <= resize(level_right, sum_right'length);
                window_count <= 1;
            else
                phase <= phase + audio_sample_rate;
                sample_valid <= '0';
                if window_count < WINDOW then
                    sum_left <= sum_left + level_left;
                    sum_right <= sum_right + level_right;
                    window_count <= window_count + 1;
                end if;
            end if;
        end if;
    end process average;
end rtl;
