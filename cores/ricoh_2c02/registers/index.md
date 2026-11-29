# Registers {#Ricoh2C02_Registers}

The CPU's interface, and the registers that control rendering:

- @ref ppu_register_decoder turns RS0-RS2, R/W and `/CS` into a strobe for
  each register access, and holds the write toggle that `$PPUSCROLL` and `$PPUADDR`
  share.
- @ref control_registers holds `$PPUCTRL` (PPUCTRL) and `$PPUMASK` (PPUMASK).
  Most of their bits only take effect once the write has ended.
- @ref clipper combines the visible dots, the left-8-pixel clipping and the
  enables into the signals that hide the background and the sprites.

The scroll registers, which `$PPUCTRL`'s name table bits, `$PPUSCROLL` and `$PPUADDR`
also write, belong to the data reader.
