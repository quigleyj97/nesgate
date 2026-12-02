# VRAM {#Ricoh2C02_VRAM}

The 2C02's VRAM interface: AD0-AD7 carry the low address byte while ALE is
high, which an external latch holds, and then the data, while A8-A13 carry
the rest of the address. Every access is two dots: an ALE dot, then a data
dot with `/RD` or `/WR` low.

- @ref vram_controller runs the accesses: one every two dots while
  rendering, and one a few dots after each CPU access to `$PPUDATA` while
  blanking, which then steps `v`.
- @ref read_buffer holds the byte the last `$PPUDATA` read fetched, which the
  next read returns.

The address comes from the @ref ppu_address_multiplexer, in the
@ref Ricoh2C02_DataReader. A `$PPUDATA` write puts its data out through the low
address latches, which is why the multiplexer can take the internal data bus.

## Palette accesses

The palette isn't in VRAM: while blanking, an address of `$3F00` or above
(TH/MUX) sends a `$PPUDATA` access to the color RAM instead. A palette write
doesn't assert `/WR`, and a palette read returns the palette entry rather
than the read buffer. The read still runs on the bus, though, and fills the
read buffer with the VRAM byte under the palette, as NESdev documents.
