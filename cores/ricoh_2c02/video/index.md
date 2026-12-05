# Video {#Ricoh2C02_Video}

The back end of the 2C02's picture: from each dot's background and sprite
pixels to the composite signal. @ref ricoh_2c02 wires them in this order:

- @ref picture_multiplexer picks the dot's palette address: the background's
  colour, the sprite's, the colour on the EXT pins, or a direct colour from
  the VRAM address. It also drives the EXT pins' colour in external color mode.
- @ref sprite_zero_hit sets `$PPUSTATUS` bit 6 when sprite 0 overlaps the
  background.
- @ref color_ram is the palette and the colour buffer: it looks the address
  up into a 6-bit colour, and lets the CPU read and write the palette
  through `$PPUDATA`.
- @ref video_generator turns the colour into the composite signal's levels,
  with the colour subcarrier, sync, burst and emphasis.

A dot's pixels reach the palette address a dot later, the colour RAM reads it
during that dot's `/PCLK`, and the video generator puts it out from the next
dot's `/PCLK`, for 8 half `CLK`s.

## Output

The real chip's DAC is analog: a resistor ladder with ten taps, and an
attenuator for emphasis. The core stops just before it.
@ref video_generator's `dac_level_L` says which tap (`L0`-`L9`) is
connected, each half `CLK`, and `tint_TINT` whether it's attenuated. Its
documentation lists NESdev's voltage for each. A DAC on the FPGA (or a
resistor network on the pins) can make composite video from them directly.

For digital video (RGB or HDMI), where the subcarrier is no use,
@ref video_generator also has `pixel_color`, the 6-bit colour it's drawing,
and `pixel_POUT`, whether the dot shows it (rather than blanking, or the
black of `$xE`/`$xF`). Together with `$PPUMASK`'s emphasis bits, that's
everything a palette lookup needs.

## Not implemented

- The DAC and the attenuator themselves, which are analog.
- The PAL 2C07's chroma decoder, which has a second bank of rows for its
  phase alternation, and its swapped red and green emphasis.
- The power-up contents of the palette, which are random on the real chip:
  here they start as 0.
