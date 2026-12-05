## Video signals {#Ricoh_2C02_Video_Signals}

### `PAL` Palette address {#Ricoh_2C02_Signal_PAL}

`PAL0`-`PAL4`: the palette entry the dot shows, from the
@ref picture_multiplexer to the @ref color_ram. Bit 4 is set for the sprite
palettes. While @ref Ricoh_2C02_Signal_TH_MUX is high, it's the VRAM
address's low five bits instead. Visual 2C02: `pal_ptr0`-`pal_ptr4`.

### `OCOL` Sprite colour {#Ricoh_2C02_Signal_OCOL}

Inside the @ref picture_multiplexer: the sprite's pixel wins over the
background's, because it's opaque and either in front or over a transparent
background pixel. It's also bit 4 of the palette address.

### `EXT` EXT colour {#Ricoh_2C02_Signal_EXT}

Inside the @ref picture_multiplexer: both pixels are transparent, so the
colour comes from the EXT pins (@ref Ricoh_2C02_Signal_EXT_IN).

### `EXT_OUT` EXT output colour {#Ricoh_2C02_Signal_EXT_OUT}

`EXT0`-`EXT3 OUT`: the low four bits of the dot's colour, background or
sprite, for the EXT pins in external color mode. When both pixels are transparent, it's entry 0 of the background's palette. The die keeps it 
inverted (`/EXT0`-`/EXT3 OUT`), and the pads latch it during `/PCLK`. Visual 
2C02: `/exp_out0`-`/exp_out3`.

### `STRIKE` Sprite 0 hit {#Ricoh_2C02_Signal_STRIKE}

Inside the @ref sprite_zero_hit: during `/PCLK`, an opaque pixel of sprite 0
is over an opaque background pixel, in the visible part of a line. It sets
the sprite 0 hit flag, `$PPUSTATUS` bit 6.

### `CB/DB` Palette read {#Ricoh_2C02_Signal_CB_DB}

Inside the @ref color_ram: the CPU is reading `$PPUDATA` while the VRAM
address is in the palette, so the colour buffer drives bits 0-5 of
@ref Ricoh_2C02_DB. The die's signal is active-low, `#CB/DB`. Visual 2C02:
node 1207 `/read_2007_output_palette`.

### `DB/CB` Palette write {#Ricoh_2C02_Signal_DB_CB}

Inside the @ref color_ram: a `$PPUDATA` write to the palette is ending
(@ref Ricoh_2C02_Signal_DB_PAR, latched during PCLK), so DB drives the bit
lines, and the addressed cell and the colour buffer take it. The die's
signal is active-low, `#DB/CB`. Visual 2C02: node 1276.

### `BW` Chroma enable {#Ricoh_2C02_Signal_BW}

Inside the @ref color_ram: the colour buffer's chroma bits pass, because the
dot is in the picture or the CPU is reading the palette, and greyscale is
off. Otherwise the chroma is 0, the grey column. The die calls it `/BW`.
Visual 2C02: node 1350.

### `CC` Chroma {#Ricoh_2C02_Signal_CC}

`CC0`-`CC3`: the hue of the colour being drawn, bits 0-3 of the palette
entry, from the @ref color_ram to the @ref video_generator. It's one latch
past the colour buffer, and 0 when @ref Ricoh_2C02_Signal_BW is low. The die
keeps it inverted, `/CC0`-`/CC3`. Visual 2C02: nodes 811, 872, 810 and 812,
`+/pal_d0_out`-`+/pal_d3_out`.

### `LL` Luma {#Ricoh_2C02_Signal_LL}

`LL0`-`LL1`: the brightness of the colour being drawn, bits 4-5 of the
palette entry, from the @ref color_ram to the @ref video_generator. It's
three latches past the colour buffer, a dot behind @ref Ricoh_2C02_Signal_CC,
which catches up in the video generator. The die keeps it inverted,
`/LL0`-`/LL1`. Visual 2C02: nodes 1216 and 1157, `+++/pal_d4_out` and
`+++/pal_d5_out`.

### `PZ` Phase taps {#Ricoh_2C02_Signal_PZ}

Inside the @ref video_generator: the phase shifter's 12 square waves, one
per hue, each a half `CLK` behind the next hue's. A hue's wave is high
while its tap is low. Three of them also time the emphasis: `/PR` (hue
`$C`), `/PG` (hue `$4`) and `/PB` (hue `$8`). Visual 2C02: nodes 193
`chroma_ring5`, 197 `chroma_ring1` and 195 `chroma_ring3` for `/PR`, `/PG`
and `/PB`.

### `PBLACK` Black {#Ricoh_2C02_Signal_PBLACK}

Inside the @ref video_generator: the chroma is `$E` or `$F`, so the dot is
black, without emphasis. Visual 2C02: node 542 `+++pal_d3-1_eq_7`.

### `POUT` Picture out {#Ricoh_2C02_Signal_POUT}

Inside the @ref video_generator, latched during `/PCLK`: the dot is in the
picture and isn't @ref Ricoh_2C02_Signal_PBLACK, so the luma decoder picks a
level from @ref Ricoh_2C02_Signal_LL. The die keeps it inverted, `/POUT`.
It's also the generator's `pixel_POUT` output. Visual 2C02: node 918.

### `L0`-`L9` DAC levels {#Ricoh_2C02_Signal_L}

The @ref video_generator's output: which of the DAC ladder's ten taps drives
`VOUT`, exactly one at a time, in order of voltage. L0 is sync, L1 and L4 the
colour burst's low and high levels, L3 black and blanking, and the rest the
luma levels (see @ref video_generator for the table of voltages). Visual
2C02: `vid_sync_l`, `vid_burst_l`, `vid_luma0_l` and so on.

### `TINT` Emphasis {#Ricoh_2C02_Signal_TINT}

The @ref video_generator's output: attenuate the DAC's level, because an
emphasis bit is set and its hue's wave is high. Only while
@ref Ricoh_2C02_Signal_POUT is high. Visual 2C02: node 954 `vid_emph`.
