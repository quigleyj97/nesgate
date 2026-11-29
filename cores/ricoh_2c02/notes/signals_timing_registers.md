## Clocks

### `PCLK` Pixel clock {#Ricoh_2C02_PCLK}

The master clock (`CLK`) divided by four, by the @ref pixel_clock. Every part
of the PPU except the video phase shifter runs on its two phases, PCLK and
`/PCLK`, which are always complementary. A dot is a PCLK phase followed by a
`/PCLK` phase. The H and V counters move during PCLK, so most logic latches
what it needs during `/PCLK`. Visual 2C02: node 106 `pclk0` (PCLK), node 58
`pclk1` (`/PCLK`).

## Timing generator signals

The @ref ppu_timing_generator's outputs. A `++` in a Visual 2C02 node name
means the signal is its range latched twice, so it's high one dot later.

### `H0'`-`H2'` Delayed H {#Ricoh_2C02_Signal_H_D}

H0-H2 latched during `/PCLK`: during a dot's `/PCLK` they follow the H
counter, and they hold through the next dot's PCLK. The die keeps H1' and H2'
inverted (`/H1'`, `/H2'`). Visual 2C02: node 614 `+hpos0`, node 1006
`+/hpos1`, node 638 `+/hpos2`.

### `H0''`-`H5''` Twice-delayed H {#Ricoh_2C02_Signal_H_DD}

H0-H5 latched during `/PCLK`, then during the next PCLK: during a dot, they
hold the H count of the dot before. Logic that runs on PCLK reads these
instead of the counter. Visual 2C02: node 282 `++hpos0`, node 1179 `++hpos1`,
node 1173 `++hpos2`, node 1167 `++hpos3`, node 1159 `++hpos4`, node 1109
`++hpos5`.

### `S/EV` Start sprite evaluation {#Ricoh_2C02_Signal_S_EV}

High during dot 66 while rendering. Visual 2C02: node 1070
`++hpos_eq_65_and_rendering`.

### `CLIP_O` Clip sprites {#Ricoh_2C02_Signal_CLIP_O}

High outside dots 9-256 (so during the left 8 pixels, 1-8) while sprite
clipping is on (@ref Ricoh_2C02_Signal_OBCLIP). The @ref clipper turns it
into @ref Ricoh_2C02_Signal_CLPO. Visual 2C02: node 1114
`++in_clip_area_and_clipping_spr`.

### `CLIP_B` Clip background {#Ricoh_2C02_Signal_CLIP_B}

The same, for the background (@ref Ricoh_2C02_Signal_BGCLIP), into
@ref Ricoh_2C02_Signal_CLPB. Visual 2C02: node 1117
`++in_clip_area_and_clipping_bg`.

### `0/HPOS` Clear sprite H positions {#Ricoh_2C02_Signal_Z_HPOS}

High during dot 340 while rendering: clears the sprite FIFO's H counters and
starts the FIFO for the next line. Visual 2C02: node 1096
`++hpos_eq_339_and_rendering`.

### `EVAL` Sprite evaluation boundary {#Ricoh_2C02_Signal_EVAL}

High for one dot at dots 64, 256 and 340 while rendering: the ends of the
secondary OAM clear, of sprite evaluation, and of the line. The die keeps it
inverted, as `/EVAL`. Visual 2C02: node 708
`++/hpos_eq_63_255_or_339_and_rendering`.

### `E/EV` End sprite evaluation {#Ricoh_2C02_Signal_E_EV}

High during dot 256 while rendering. Visual 2C02: node 1009
`++hpos_eq_255_and_rendering`.

### `I/OAM2` Initialize secondary OAM {#Ricoh_2C02_Signal_I_OAM2}

High during dots 1-64 while rendering, when secondary OAM is cleared. Visual
2C02: node 357 `++hpos_lt_64_and_rendering`.

### `OBJ_READ` Sprite fetches {#Ricoh_2C02_Signal_OBJ_READ}

High during dots 257-320 while rendering, when the sprites' patterns are
fetched. Visual 2C02: node 328 `++hpos_eq_256_to_319_and_rendering`.

### `VIS` Visible {#Ricoh_2C02_Signal_VIS}

High during dots 1-256 of lines 0-239 while rendering: the dots that output
pixels. The die keeps it inverted, as `/VIS`. Visual 2C02: node 283
`++/in_visible_frame_and_rendering`.

### `F/NT` Fetch name table {#Ricoh_2C02_Signal_F_NT}

High during dots 1-2 of every 8 while rendering (1-2, 9-10, ..., 337-338),
when a name table byte is fetched. It's also high during the sprite fetches,
whose name table fetches are garbage. The die keeps it inverted, as `#F/NT`.
Visual 2C02: node 1051 `++/hpos_mod_8_eq_0_or_1_and_rendering`.

### `F/AT` Fetch attribute table {#Ricoh_2C02_Signal_F_AT}

High for dots 3-4 of every 8 in the background fetch region
(@ref Ricoh_2C02_Signal_FO), when an attribute byte is fetched. Unlike the
other fetch signals it's only latched once, so it rises during the `/PCLK` of
dot 2 and falls during the `/PCLK` of dot 4: half a dot ahead. Visual 2C02:
node 1162 `+hpos_eq_0-255_or_320-335_and_hpos_mod_8_eq_2_or_3_and_rendering`.

### `F/TA` Fetch tile A {#Ricoh_2C02_Signal_F_TA}

High during dots 5-6 of every 8 in the background fetch region, when the low
pattern byte is fetched. Visual 2C02: node 1093
`++hpos_eq_0-255_or_320-335_and_hpos_mod_8_eq_4_or_5_and_rendering`.

### `F/TB` Fetch tile B {#Ricoh_2C02_Signal_F_TB}

High during dots 7-8 of every 8 in the background fetch region, when the high
pattern byte is fetched. Visual 2C02: node 1091
`++hpos_eq_0-255_or_320-335_and_hpos_mod_8_eq_6_or_7_and_rendering`.

### `FO` Background fetch region {#Ricoh_2C02_Signal_FO}

High during dots 1-256 and 321-336 while rendering: the dots whose fetches
feed the background shift registers, which shift while it's high. The die
names this node `/FO` ("fetch output enable"), but its level is the same as
here: high in the region. Visual 2C02: node 1090
`++hpos_eq_0-255_or_320-335_and_rendering`.

### `SC/CNT` Scroll counter copy {#Ricoh_2C02_Signal_SC_CNT}

High during dots 280-304 of every line while rendering is enabled
(@ref Ricoh_2C02_Signal_BLACK low): the HBlank flip-flop, set at dot 279 and
reset at 304. The tile counters only use it on the pre-render line, to copy
the vertical scroll from the scroll registers. Visual 2C02: node 1003
`+hpos_eq_279_to_303_and_rendering_enabled`.

### `SYNC` Sync {#Ricoh_2C02_Signal_SYNC}

High while the video output is at sync level: dots 280-304 of most lines
(hsync), and on the VSync lines, from dot 280 of line 244 to dot 279 of line
247, except dots 257-279 (the serrations). It's the front porch flip-flop
(set at dot 256, reset at 279) NORed with the die's `VSYNC`, which is low
during hsync and the VSync lines. Visual 2C02: node 915 `in_range_2`.

### `BURST` Color burst {#Ricoh_2C02_Signal_BURST}

High during dots 309-323, unless @ref Ricoh_2C02_Signal_SYNC is: the color
burst flip-flop, set at dot 308 and reset at 323. There's no burst on the
VSync lines. Visual 2C02: node 547 `in_range_3`.

### `PICTURE` Picture {#Ricoh_2C02_Signal_PICTURE}

High while the video output carries the picture, including its borders: from
dot 329 of line 261 to dot 270 of line 241, except dots 271-328 of each line,
which are the back porch flip-flop (set at dot 270, reset at 328). The die
keeps it inverted, as `/PICTURE`. Visual 2C02: node 949 `++/in_draw_range`.

### `RESCL` VBlank clear {#Ricoh_2C02_Signal_RESCL}

High from dot 1 of the pre-render line, 261, to dot 0 of line 0. It clears
the VBlank, sprite 0 hit and sprite overflow flags, and the reset flip-flop
(@ref Ricoh_2C02_Signal_RC). Also called `VCLR`. Visual 2C02: node 604
`vbl_clear_flags`.

### `VB` VBlank {#Ricoh_2C02_Signal_VB}

High from dot 0 of line 240 to dot 0 of line 0 (the VBlank flip-flop, set by
V row 6 and reset by V row 5). It cuts off the H decoder rows that only
matter on visible lines. Visual 2C02: node 1100 `in_vblank`.

### `BLNK` Blank {#Ricoh_2C02_Signal_BLNK}

High while the PPU isn't rendering: from line 240 to the pre-render line, 261
(the BLNK flip-flop), and whenever rendering is disabled
(@ref Ricoh_2C02_Signal_BLACK). It cuts off the H decoder rows of the
fetches, and the rest of the chip treats it as "the CPU may use the VRAM
bus". Reset doesn't clear its flip-flop, so after a reset during VBlank it
stays high until the pre-render line. Visual 2C02: node 1030
`not_rendering`.

### `VSET` VBlank set {#Ricoh_2C02_Signal_VSET}

High on line 241, from the `/PCLK` of dot 0: V row 4 latched. The
@ref vblank_interrupt sets the VBlank flag as it rises. The die keeps it
inverted, as `/VSET`. Visual 2C02: node 1015 `+/vpos_eq_241_2`.

### `V_IN` V counter step {#Ricoh_2C02_Signal_V_IN}

High during dot 340: H row 23, unlatched. It's the V counter's carry in, so
the V counter steps at the next dot. Visual 2C02: node 116 `hpos_eq_340`.

### `HC` H counter clear {#Ricoh_2C02_Signal_HC}

H row 23 (dot 340), or dot 339 of a short frame's pre-render line, latched
during `/PCLK`: the H counter reads 0 at the next dot. Every other frame,
while rendering, the even/odd flip-flop lets dot 339 of the pre-render line
clear it, so that line is a dot short. The flip-flop toggles as V8 rises, at
line 256, and reset clears it, so the second frame after reset is the first
short one. Visual 2C02: node 171 `+move_to_next_line`, node 802 `skip_dot`
(the skip).

### `VC` V counter clear {#Ricoh_2C02_Signal_VC}

@ref Ricoh_2C02_Signal_HC on line 261 (V row 2): the V counter reads 0 when
the next line starts. Visual 2C02: node 172 `+clear_vpos_next`.

### `INT` Interrupt {#Ricoh_2C02_Signal_INT}

The VBlank flag ANDed with @ref Ricoh_2C02_Signal_VBL, from the
@ref vblank_interrupt. The `/INT` pin is its complement, open drain; on the
NES it's the CPU's `/NMI`. Visual 2C02: node 988 `_int` (the pin: node 1031
`int`).

## Register signals

### `CS` Chip select {#Ricoh_2C02_Signal_CS}

The `/CS` pin, inverted: high while the CPU is accessing a PPU register. The
NES decodes it from `$PPUCTRL`-`$3FFF` and M2. Visual 2C02: node 77 `_io_ce`
(the pin: node 5 `io_ce`).

### `RD` CPU read {#Ricoh_2C02_Signal_RD}

High while the CPU reads a register (R/W high, `/CS` low): the data pins
drive the internal data bus out. The die keeps it inverted. Visual 2C02:
node 31 `_io_rw_buf`.

### `WR` CPU write {#Ricoh_2C02_Signal_WR}

High while the CPU writes a register (R/W low, `/CS` low): the data pins
drive the internal data bus in. The die keeps it inverted. Visual 2C02: node
13 `_io_dbe`.

### `W0` Write `$PPUCTRL` {#Ricoh_2C02_Signal_W0}

High while the CPU writes `$PPUCTRL` (PPUCTRL). This strobe, and the ones
below, are the die's register select outputs (all active-low) NORed with
`/CS`, as every block that uses them does. Visual 2C02: node 487 `/w2000`.

### `W1` Write `$PPUMASK` {#Ricoh_2C02_Signal_W1}

High while the CPU writes `$PPUMASK` (PPUMASK). Visual 2C02: node 481 `/w2001`.

### `R2` Read `$PPUSTATUS` {#Ricoh_2C02_Signal_R2}

High while the CPU reads `$PPUSTATUS` (PPUSTATUS). It also resets the
`$PPUSCROLL`/`$PPUADDR` write toggle. Visual 2C02: node 205 `/r2002`.

### `W3` Write `$OAMADDR` {#Ricoh_2C02_Signal_W3}

High while the CPU writes `$OAMADDR` (OAMADDR). Visual 2C02: node 463 `/w2003`.

### `W4` Write `$OAMDATA` {#Ricoh_2C02_Signal_W4}

High while the CPU writes `$OAMDATA` (OAMDATA). Visual 2C02: node 341 `/w2004`.

### `R4` Read `$OAMDATA` {#Ricoh_2C02_Signal_R4}

High while the CPU reads `$OAMDATA` (OAMDATA). Visual 2C02: node 83 `/r2004`.

### `W5/1` First write to `$PPUSCROLL` {#Ricoh_2C02_Signal_W5_1}

High while the CPU writes `$PPUSCROLL` (PPUSCROLL) with the write toggle clear:
the X scroll. Visual 2C02: node 297 `/w2005a`.

### `W5/2` Second write to `$PPUSCROLL` {#Ricoh_2C02_Signal_W5_2}

High while the CPU writes `$PPUSCROLL` with the write toggle set: the Y scroll.
Visual 2C02: node 291 `/w2005b`.

### `W6/1` First write to `$PPUADDR` {#Ricoh_2C02_Signal_W6_1}

High while the CPU writes `$PPUADDR` (PPUADDR) with the write toggle clear: the
high byte. Visual 2C02: node 255 `/w2006a`.

### `W6/2` Second write to `$PPUADDR` {#Ricoh_2C02_Signal_W6_2}

High while the CPU writes `$PPUADDR` with the write toggle set: the low byte.
Visual 2C02: node 244 `/w2006b`.

### `W7` Write `$PPUDATA` {#Ricoh_2C02_Signal_W7}

High while the CPU writes `$PPUDATA` (PPUDATA). Visual 2C02: node 414 `/w2007`.

### `R7` Read `$PPUDATA` {#Ricoh_2C02_Signal_R7}

High while the CPU reads `$PPUDATA` (PPUDATA). Visual 2C02: node 387 `/r2007`.

### `I1/32` Address increment {#Ricoh_2C02_Signal_I_1_32}

`$PPUCTRL` bit 2: the VRAM address steps by 32 (down a row of the name table)
after each `$PPUDATA` access, rather than by 1. Visual 2C02: node 1277
`addr_inc_out`.

### `OBSEL` Sprite pattern table {#Ricoh_2C02_Signal_OBSEL}

`$PPUCTRL` bit 3: 8x8 sprites' patterns come from `$1000` rather than `$0000`.
The die keeps it inverted. Visual 2C02: node 1182 `/spr_pat_out`.

### `BGSEL` Background pattern table {#Ricoh_2C02_Signal_BGSEL}

`$PPUCTRL` bit 4: the background's patterns come from `$1000` rather than
`$0000`. The die keeps it inverted. Visual 2C02: node 1177 `/bkg_pat_out`.

### `O8/16` Sprite size {#Ricoh_2C02_Signal_O_8_16}

`$PPUCTRL` bit 5: sprites are 8x16 rather than 8x8. Visual 2C02: node 1058
`spr_size_out`.

### `EXT_SELECT` Slave mode {#Ricoh_2C02_Signal_EXT_SELECT}

`$PPUCTRL` bit 6, inverted: the PPU reads the EXT pins as its backdrop color,
rather than driving them with its own color. The NES grounds the EXT pins,
so games leave the bit clear. The die keeps it inverted, as `/EXT_SELECT`.

On most docs, this is labeled the 'Master/Slave' bit. For obvious reasons I am
not using that naming internally, but mentioning it here for posterity. Visual
2C02: node 23 `slave_mode`.

### `VBL` NMI enable {#Ricoh_2C02_Signal_VBL}

`$PPUCTRL` bit 7: raise the interrupt (@ref Ricoh_2C02_Signal_INT) while the
VBlank flag is set. It takes effect during the write. Visual 2C02: node 1125
`enable_nmi`.

### `B/W` Grayscale {#Ricoh_2C02_Signal_BnW}

`$PPUMASK` bit 0: grayscale. Colors are read from the palette with their low 4
bits cleared, which leaves the grays of column 0. It takes effect during the
write. Visual 2C02: node 1111 `pal_mono`.

### `BGCLIP` Clip background {#Ricoh_2C02_Signal_BGCLIP}

`$PPUMASK` bit 1, inverted: hide the background in the left 8 pixels. The die
keeps it inverted, as `/BGCLIP`. Visual 2C02: node 1161 `bkg_clip_out`.

### `OBCLIP` Clip sprites {#Ricoh_2C02_Signal_OBCLIP}

`$PPUMASK` bit 2, inverted: hide the sprites in the left 8 pixels. The die keeps
it inverted, as `/OBCLIP`. Visual 2C02: node 1153 `spr_clip_out`.

### `BGE` Background enable {#Ricoh_2C02_Signal_BGE}

`$PPUMASK` bit 3: show the background. Visual 2C02: node 1280 `bkg_enable_out`.

### `OBE` Sprite enable {#Ricoh_2C02_Signal_OBE}

`$PPUMASK` bit 4: show the sprites. Visual 2C02: node 1267 `spr_enable_out`.

### `BLACK` Rendering disabled {#Ricoh_2C02_Signal_BLACK}

High while neither @ref Ricoh_2C02_Signal_BGE nor @ref Ricoh_2C02_Signal_OBE
is set: the PPU doesn't fetch anything, and @ref Ricoh_2C02_Signal_BLNK is
high. Visual 2C02: node 1133 `rendering_disabled`.

### `TR` Emphasize red {#Ricoh_2C02_Signal_TR}

`$PPUMASK` bit 5. The die keeps it inverted, as `/TR`. Visual 2C02: node 1184
`/emph0_out`.

### `TG` Emphasize green {#Ricoh_2C02_Signal_TG}

`$PPUMASK` bit 6. The die keeps it inverted, as `/TG`. Visual 2C02: node 1168
`/emph1_out`.

### `TB` Emphasize blue {#Ricoh_2C02_Signal_TB}

`$PPUMASK` bit 7. Unlike bits 1-6, it takes effect during the write. The die
keeps it inverted, as `/TB`. Visual 2C02: node 1128 `/emph2_out`.

### `CLPB` Hide background {#Ricoh_2C02_Signal_CLPB}

High while the background mustn't be drawn: outside the visible dots, in the
left 8 pixels while clipping (@ref Ricoh_2C02_Signal_CLIP_B), or while it's
disabled (@ref Ricoh_2C02_Signal_BGE). From the @ref clipper. The die keeps it
inverted, as `/CLPB`.

### `CLPO` Hide sprites {#Ricoh_2C02_Signal_CLPO}

The same for the sprites (@ref Ricoh_2C02_Signal_CLIP_O,
@ref Ricoh_2C02_Signal_OBE), from the @ref clipper.
