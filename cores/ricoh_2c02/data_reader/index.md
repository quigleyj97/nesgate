# The data reader {#Ricoh2C02_DataReader}

The part of the 2C02 that fetches the background from VRAM and turns it into
a pixel every dot, and that addresses VRAM for everything else. It takes up
about a quarter of the die. @ref ricoh_2c02 wires its entities together:

- @ref scroll_registers hold `t` and `x`, which the CPU writes through
  `$PPUCTRL`, `$PPUSCROLL` and `$PPUADDR`.
- @ref tile_counters are `v`: the address the background is fetched from,
  stepped and reloaded from `t` at set dots while rendering, and the CPU's
  `$PPUDATA` address while blanking.
- @ref pattern_address_register builds the pattern table address for the
  background and sprite pattern fetches, including the sprites' vertical
  flip.
- @ref ppu_address_multiplexer picks the name table, attribute or pattern
  address, or the `$PPUDATA` write data, for the address pins.
- @ref background_color holds the fetched pattern and attribute bits in
  shift registers, and picks the pixel for the fine X scroll.

The fetches themselves are timed by the timing generator and run by the
@ref vram_controller (see @ref Ricoh2C02_VRAM). A background tile takes 8
dots, four two-dot accesses: the name table byte on dots 1-2, the attribute
byte on 3-4, the pattern low byte on 5-6 and the high byte on 7-8. Two tiles
are fetched ahead, on dots 321-336 of the previous line.

## Timing

The timing generator's signals reach the data reader through one or two
latches, so they're a half dot or a dot behind the H counter. The
testbenches work them out from the H decoder's rows in
`fetch_timing.py`, which also documents the delays. With them, coarse X steps
at the end of dots 8, 16, ... 256, 328 and 336, Y at the end of dot 256, and
the horizontal and vertical copies from `t` land on dot 257 and dots 280-304
of the pre-render line, as NESdev documents.

The background pixel for screen x comes out of @ref background_color during
dot `x + 2`.
