# Timing {#Ricoh2C02_Timing}

The clocks, counters and decoders that time every dot, line and frame, and
the VBlank interrupt:

- @ref pixel_clock divides the master clock by four into PCLK and `/PCLK`
  (see @ref Ricoh_2C02_PCLK).
- @ref hv_counter, twice: the H counter counts the dots of a line (0-340),
  and the V counter the lines of a frame (0-261).
- @ref hv_decoder matches the counts against the dots and lines the rest of
  the chip acts on.
- @ref ppu_timing_generator latches the decoder's rows into the control
  signals: the fetches, the sprite evaluation phases, the video signal's
  sync, burst and picture, VBlank, and the counter clears, including the
  dot skipped on every other frame.
- @ref frame_timing wires the counters, the decoder and the timing
  generator into the loop that times a frame.
- @ref vblank_interrupt holds the VBlank flag (`$PPUSTATUS` bit 7) and drives
  `/INT`.

## Testing

Each entity has a cocotb testbench. `verify_frame_timing.py` runs whole
frames through @ref frame_timing and checks its outputs against NESdev's
frame timing: the length of lines and frames, the dot skipped on every other
frame (and what happens when rendering is disabled over it), the lines of
VBlank, the dots of every fetch, and the sync, burst and picture of each kind
of line in NESdev's NTSC video tables. `verify_hv_decoder.py` checks every
decoder row against the same documentation, independently of the masks. The
timing generator's own testbench drives the rows by hand, to check the latch
delays and the counter clears one at a time.

Most outputs are a decoder row latched twice, so they're high one dot after
their row: the secondary OAM clear's row matches dots 0-63, and
@ref Ricoh_2C02_Signal_I_OAM2 is high during NESdev's cycles 1-64.

NESdev's NTSC video page numbers its dots so that the active picture starts
at dot 1, which is the timing generator's dot 4: every boundary of every
segment in its tables is 3 dots ahead of the timing generator's signals.
The tables give the VSync serrations as 32 dots, but they start 23 dots
before the next sync pulse, and the pulse and serration together make a
line, so they're 23. This core follows the die, which agrees.
