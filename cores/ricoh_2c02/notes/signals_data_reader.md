# Data reader signals #{Ricoh_2C02_Data_Signals}

### `FH` Fine X scroll {#Ricoh_2C02_Signal_FH}

NESdev's `x`: the first `$PPUSCROLL` write's D0-D2, from the
@ref scroll_registers. It picks the pixel out of the
@ref background_color shift registers. Visual 2C02: `finex0`-`finex2`.

### `FV` Fine Y scroll {#Ricoh_2C02_Signal_FV}

`t` bits 12-14, from the @ref scroll_registers: the second `$PPUSCROLL` write's
D0-D2, or the first `$PPUADDR` write's D4-D5 (which clears bit 14). Visual
2C02: nodes 2341, 2340 and 2339 (`vramaddr_t12`-`t14`).

### `NTH` Horizontal name table {#Ricoh_2C02_Signal_NTH}

`t` bit 10, from the @ref scroll_registers: `$PPUCTRL` bit 0, or the first
`$PPUADDR` write's D2. Visual 2C02: node 2343 `vramaddr_t10`.

### `NTV` Vertical name table {#Ricoh_2C02_Signal_NTV}

`t` bit 11, from the @ref scroll_registers: `$PPUCTRL` bit 1, or the first
`$PPUADDR` write's D3. Visual 2C02: node 2342 `vramaddr_t11`.

### `TV` Coarse Y scroll {#Ricoh_2C02_Signal_TV}

`t` bits 5-9, from the @ref scroll_registers: the second `$PPUSCROLL` write's
D3-D7, or the first `$PPUADDR` write's D0-D1 (bits 3-4) and the second's D5-D7
(bits 0-2). Visual 2C02: `vramaddr_t5`-`t9`.

### `TH` Coarse X scroll {#Ricoh_2C02_Signal_TH}

`t` bits 0-4, from the @ref scroll_registers: the first `$PPUSCROLL` write's
D3-D7, or the second `$PPUADDR` write's D0-D4. Visual 2C02:
`vramaddr_t0`-`t4`.

### `THO` Coarse X {#Ricoh_2C02_Signal_THO}

`v` bits 0-4, from the @ref tile_counters. Bit 1 picks the attribute
quadrant in the @ref background_color. The picture multiplexer also takes
`THO` as the palette index during palette accesses
(@ref Ricoh_2C02_Signal_TH_MUX), since the palette address is `v`'s low five
bits. Visual 2C02: node 1558 `vramaddr_v0_out` and so on.

### `TVO` Coarse Y {#Ricoh_2C02_Signal_TVO}

`v` bits 5-9, from the @ref tile_counters. Bit 1 picks the attribute
quadrant in the @ref background_color. Visual 2C02: node 2268
`vramaddr_v5_out` and so on.

### `FVO` Fine Y {#Ricoh_2C02_Signal_FVO}

`v` bits 12-14, from the @ref tile_counters: the row of the background
tiles being fetched (@ref pattern_address_register). The die sends it out
inverted, as `/FVO`. Visual 2C02: node 1872 `vramaddr_/v12` and so on.

### `NT_ADR` Name table address {#Ricoh_2C02_Signal_NT_ADR}

From the @ref tile_counters, to the @ref ppu_address_multiplexer: `$PPUCTRL |
(v & $0FFF)` while rendering, or `v` itself while blanking, for `$PPUDATA`.

### `AT_ADR` Attribute address {#Ricoh_2C02_Signal_AT_ADR}

From the @ref tile_counters, to the @ref ppu_address_multiplexer: `$23C0 |
(v & $0C00) | ((v >> 4) & $38) | ((v >> 2) & $07)`.

### `THSTEP`, `TVSTEP` Step the tile counters {#Ricoh_2C02_Signal_THSTEP}

Internal to the @ref tile_counters, during `/PCLK`. THSTEP steps coarse X
and NTH at the end of each background tile fetch, and TVSTEP fine Y, coarse
Y and NTV at @ref Ricoh_2C02_Signal_E_EV. @ref Ricoh_2C02_Signal_TSTEP
drives both.

### `THLOAD`, `TVLOAD` Copy `t` into `v` {#Ricoh_2C02_Signal_THLOAD}

Internal to the @ref tile_counters, during `/PCLK`. THLOAD copies the
horizontal bits a dot after @ref Ricoh_2C02_Signal_E_EV (dot 257), and
TVLOAD the vertical bits during @ref Ricoh_2C02_Signal_SC_CNT on the
pre-render line (dots 280-304). Both copy all of `t` a dot or so after the
second `$PPUADDR` write.

### `TVZ`, `0/TV` Coarse Y wraps at 29 {#Ricoh_2C02_Signal_Z_TV}

Internal to the @ref tile_counters. TVZ spots coarse Y at 29 with a carry in
while rendering, and `0/TV`, two latches later, pulls coarse Y's outputs low
as it steps, so the counter clears instead of reaching 30.

### `PAT_ADR` Pattern address {#Ricoh_2C02_Signal_PAT_ADR}

From the @ref pattern_address_register, to the
@ref ppu_address_multiplexer: the pattern table address of the tile row
being fetched, for the background or, during
@ref Ricoh_2C02_Signal_OBJ_READ, a sprite. The die keeps it inverted, as
`/PAD`. Visual 2C02: node 9046 for bit 0, and so on.

### `O` Load the tile index {#Ricoh_2C02_Signal_O}

Internal to the @ref pattern_address_register: a pulse during the PCLK of
dot 3 of every 8, after the name table fetch, that latches the tile index
from @ref Ricoh_2C02_PD and @ref Ricoh_2C02_OB, and the sprite's row
(@ref Ricoh_2C02_Signal_OV).

### `V. INV` Vertical flip {#Ricoh_2C02_Signal_VINV}

Internal to the @ref pattern_address_register: the sprite's attribute bit 7
(@ref Ricoh_2C02_OB bit 7), latched during PCLK while
@ref Ricoh_2C02_Signal_OBJ_RD_ATTR is high. It inverts the sprite's row.

### `PARR`, `PAH`, `PAL` Address sources {#Ricoh_2C02_Signal_PARR}

Internal to the @ref ppu_address_multiplexer. PARR selects the pattern
address (while rendering, when H2' is high), PAH the name table address for
the high six bits, and PAL for the low eight (both when neither PARR nor
@ref Ricoh_2C02_Signal_F_AT is high, PAL also cut by
@ref Ricoh_2C02_Signal_DB_PAR).

### `PA` PPU address {#Ricoh_2C02_Signal_PA}

From the @ref ppu_address_multiplexer, latched during PCLK: A8-A13 go to the
pins, and A0-A7 out on AD0-AD7 when the PPU isn't reading. During
@ref Ricoh_2C02_Signal_DB_PAR, A0-A7 carry the `$PPUDATA` write's data
instead. The die keeps it inverted, as `/PA0-13`. Visual 2C02:
`/_ab0`-`/_ab13`.

### `BGC` Background color {#Ricoh_2C02_Signal_BGC}

From the @ref background_color, to the picture multiplexer: the background
pixel, bits 0-1 from the pattern and 2-3 from the attribute. 0 when clipped
(@ref Ricoh_2C02_Signal_CLPB). Visual 2C02: `pixel_color0`-`3`.

### `PD/SR`, `SRLOAD`, `STEP`, `STEP2`, `NEXTS`, `PD/SEL` Shift register control {#Ricoh_2C02_Signal_SRLOAD}

Internal to the @ref background_color, all during `/PCLK` except NEXTS.
PD/SR latches the pattern low byte (@ref Ricoh_2C02_Signal_F_TA), PD/SEL the
attribute byte (@ref Ricoh_2C02_Signal_F_AT), and SRLOAD loads both pattern
bytes and the attribute bits into the next tile's registers, at the end of
@ref Ricoh_2C02_Signal_F_TB. STEP shifts the next tile's registers and STEP2
the pixel registers, while @ref Ricoh_2C02_Signal_FO is high. NEXTS, during
PCLK, moves every cell's node to its output.

## VRAM controller signals

### `ALE` Address latch enable {#Ricoh_2C02_Signal_ALE}

The ALE pin, from the @ref vram_controller: high while AD0-AD7 carry the low
address byte, for the external latch. The die makes it inverted, as `/ALE`.
Visual 2C02: node 1593 `/_ale`.

### `RD` VRAM read {#Ricoh_2C02_Signal_VRAM_RD}

The `/RD` pin, inverted, from the @ref vram_controller: high through the
data dot of each rendering fetch, and during
@ref Ricoh_2C02_Signal_PD_RB. Visual 2C02: node 1960 `_rd`.

### `WR` VRAM write {#Ricoh_2C02_Signal_VRAM_WR}

The `/WR` pin, inverted, from the @ref vram_controller: high during
@ref Ricoh_2C02_Signal_DB_PAR, unless the address is in the palette
(@ref Ricoh_2C02_Signal_TH_MUX). Visual 2C02: node 2048 `_wr`.

### `DB/PAR` Data bus to the address latches {#Ricoh_2C02_Signal_DB_PAR}

From the @ref vram_controller, a dot after the ALE of a `$PPUDATA` write: the
@ref ppu_address_multiplexer puts @ref Ricoh_2C02_DB out on A0-A7, and so
on AD0-AD7, as the data. It's high from one `/PCLK` to the next. Visual
2C02: node 1275 `write_2007_ended_2`.

### `PD/RB` VRAM to the read buffer {#Ricoh_2C02_Signal_PD_RB}

From the @ref vram_controller, a dot after the ALE of a `$PPUDATA` read: the
@ref read_buffer takes @ref Ricoh_2C02_PD. It's high from one PCLK to the
next. Visual 2C02: node 2325 `read_2007_ended_2`.

### `TSTEP` Tile counter step {#Ricoh_2C02_Signal_TSTEP}

From the @ref vram_controller, after each `$PPUDATA` access: steps `v` (the
@ref tile_counters) once, through one `/PCLK`. Visual 2C02: node 2266
`reading_or_writing_2007`.

### `TH/MUX` Palette access {#Ricoh_2C02_Signal_TH_MUX}

From the @ref vram_controller: the address is `$3F00` or above while
blanking. The picture multiplexer then indexes the palette with
@ref Ricoh_2C02_Signal_THO, `v`'s low five bits, a `$PPUDATA` write goes to
the palette instead of VRAM, and a read returns the palette instead of the
read buffer. Visual 2C02: node 1266 `ab_in_palette_range_and_not_rendering_2`.

### `XRB` Disconnect the read buffer {#Ricoh_2C02_Signal_XRB}

From the @ref vram_controller: low only while the CPU reads `$PPUDATA` outside
the palette, so the @ref read_buffer drives @ref Ricoh_2C02_DB then, and is
off the bus otherwise. Visual 2C02: node 2327 `read_2007_output_vrambuf_2`.
