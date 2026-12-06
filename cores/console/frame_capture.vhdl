library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

--! @file
--! @brief Captures the 2C02's picture into a 256x240 frame, from its video
--! outputs
--! @details A digital video output (such as HDMI) needs each dot's colour
--! and where it goes in the frame. The @ref ricoh_2c02 puts out the colour
--! (`pixel_color`), but not its position, so this entity works it out from
--! the composite signal's sync, the DAC's lowest level (`dac_level_L` bit 0,
--! see @ref video_generator), the way a TV does. It writes each line of the
--! picture into a frame buffer as `write_address` (the line in bits 15-8,
--! the pixel in 7-0) and `write_data` (the colour), one pixel per
--! @ref metaclock while `write_enable` is high.
--!
--! It relies on NESdev's NTSC timing, as the 2C02 core produces it:
--!
--! - **Dots.** A dot is four `CLK` cycles, which at one @ref metaclock per
--!   `CLK` half-cycle is 8 metaclocks. The colour and the sync both change on
--!   dot boundaries, in step, so the sync's rising edge gives the dot phase.
--!   Each dot's colour is sampled in the middle of the dot, 4 metaclocks
--!   after a boundary.
--! - **Lines.** Every line has a sync pulse that starts at dot 280 and lasts
--!   25 dots (horizontal sync, dots 280-304 by the H counter), and pixel `x`
--!   of a line is shown at dot `x` + 4 of the same line, so it's exactly
--!   276 - `x` dots before that line's sync starts. The dots are kept in a
--!   ring buffer, and when the sync starts, the 256 pixels before it are
--!   copied into the frame. Counting back from the sync of the same line
--!   keeps the picture in place on the odd frames, whose pre-render line is a
--!   dot short.
--! - **Frames.** The vertical sync inverts the horizontal sync on lines 244
--!   to 246: each of their pulses lasts 318 dots, ending at dot 257 of the
--!   next line. The last ends on line 247, so after every long pulse the
--!   line counter is set to 246, and the sync starting on line 247 moves it
--!   to 247 (the first two long pulses leave lines 245 and 246 counted as
--!   247, which doesn't matter in vertical blank). The start of every sync
--!   pulse steps the line, wrapping from 261 to 0. Lines 0-239 are the
--!   picture.
--!
--! Nothing is written until the first vertical sync, and `locked` is high
--! from then on. While the 2C02 is in reset its pixel clock stops, and so
--! do the writes, so the frame keeps its last picture.
--!
--! Emphasis isn't captured: the 2C02 applies it in the DAC, and doesn't put
--! out the `$PPUMASK` bits.
entity frame_capture is
    port(
        --! @ref metaclock: one cycle per half of `CLK`
        metaclock: in std_ulogic;
        --! The composite signal is at its sync level (`dac_level_L` bit 0)
        sync_level: in std_ulogic;
        --! The colour of the dot being output (`pixel_color`)
        pixel_color: in std_ulogic_vector(5 downto 0);
        --! Write `write_data` to the frame buffer at `write_address`
        write_enable: out std_ulogic;
        --! The pixel to write: the line (0-239) in bits 15-8, and the pixel
        --! (0-255) in bits 7-0
        write_address: out std_ulogic_vector(15 downto 0);
        --! The pixel's colour
        write_data: out std_ulogic_vector(5 downto 0);
        --! High once the first vertical sync has been seen
        locked: out std_ulogic
    );
end entity frame_capture;

architecture rtl of frame_capture is
    --! Metaclocks per dot
    constant DOT_METACLOCKS: positive := 8;
    --! The metaclock of each dot its colour is sampled on, counting from 0 at
    --! the dot's first
    constant SAMPLE_PHASE: natural := 4;
    --! Dots from pixel 0 to the start of the sync on the same line (dot 280
    --! less dot 4)
    constant SYNC_AFTER_PIXEL_0: natural := 276;
    --! A sync pulse at least this many dots long is vertical sync
    constant LONG_PULSE_DOTS: natural := 128;
    --! The line the last vertical sync pulse ends on, less one
    constant LINE_BEFORE_SYNC_END: natural := 246;
    constant LINES: positive := 262;
    constant PICTURE_LINES: positive := 240;

    --! The last dots' colours, by `dot_index`
    type ring_t is array(0 to 511) of std_ulogic_vector(5 downto 0);
    signal ring: ring_t := (others => (others => '0'));

    signal sync_last: std_ulogic := '0';
    --! The sync starts on this metaclock
    signal sync_starts: boolean;
    --! The metaclock of the current dot, from 0
    signal phase: natural range 0 to DOT_METACLOCKS - 1 := 0;
    --! The phase this metaclock is at
    signal phase_now: natural range 0 to DOT_METACLOCKS - 1;
    --! Where the next dot's colour goes in the ring
    signal dot_index: unsigned(8 downto 0) := (others => '0');
    --! Dots since the sync pulse started, up to `LONG_PULSE_DOTS`
    signal pulse_dots: natural range 0 to LONG_PULSE_DOTS := 0;
    --! The line the last sync pulse started on
    signal line: natural range 0 to LINES - 1 := 0;
    signal synced: std_ulogic := '0';

    --! Copying a line into the frame
    signal copying: std_ulogic := '0';
    --! Where pixel 0 of the line being copied is in the ring
    signal copy_base: unsigned(8 downto 0) := (others => '0');
    --! The pixel being read from the ring
    signal copy_x: unsigned(7 downto 0) := (others => '0');
    --! The line being copied
    signal copy_line: unsigned(7 downto 0) := (others => '0');
    --! The ring's output: the colour of pixel `out_x`
    signal ring_data: std_ulogic_vector(5 downto 0) := (others => '0');
    signal out_valid: std_ulogic := '0';
    signal out_x: unsigned(7 downto 0) := (others => '0');
begin
    sync_starts <= sync_level = '1' and sync_last = '0';
    phase_now <= 0 when sync_starts else (phase + 1) mod DOT_METACLOCKS;

    process(metaclock)
        variable next_line: natural range 0 to LINES - 1;
    begin
        if rising_edge(metaclock) then
            sync_last <= sync_level;
            phase <= phase_now;

            -- #region Dots into the ring
            if phase_now = SAMPLE_PHASE then
                ring(to_integer(dot_index)) <= pixel_color;
                dot_index <= dot_index + 1;
                if sync_level = '1' and pulse_dots < LONG_PULSE_DOTS then
                    pulse_dots <= pulse_dots + 1;
                end if;
            end if;
            ring_data <= ring(to_integer(copy_base + copy_x));
            -- #endregion

            -- #region Lines and frames
            if sync_level = '0' and sync_last = '1' then
                if pulse_dots = LONG_PULSE_DOTS then
                    line <= LINE_BEFORE_SYNC_END;
                    synced <= '1';
                end if;
                pulse_dots <= 0;
            end if;

            out_valid <= copying;
            out_x <= copy_x;
            if sync_starts then
                next_line := (line + 1) mod LINES;
                line <= next_line;
                if synced = '1' and next_line < PICTURE_LINES then
                    copying <= '1';
                    copy_line <= to_unsigned(next_line, 8);
                    -- The last dot written is pixel 275
                    copy_base <= dot_index - SYNC_AFTER_PIXEL_0;
                end if;
                copy_x <= (others => '0');
            elsif copying = '1' then
                if copy_x = 255 then
                    copying <= '0';
                end if;
                copy_x <= copy_x + 1;
            end if;
            -- #endregion
        end if;
    end process;

    write_enable <= out_valid;
    write_address <= std_ulogic_vector(copy_line & out_x);
    write_data <= ring_data;
    locked <= synced;
end architecture rtl;
