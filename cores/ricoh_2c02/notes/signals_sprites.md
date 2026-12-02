## Sprite signals {#Ricoh_2C02_Sprite_Signals}

### `OAM8` Temp OAM address {#Ricoh_2C02_Signal_OAM8}

From the @ref sprite_evaluation to the @ref oam: addresses the temp OAM (the
secondary OAM) rather than the main one. High on every other dot of a visible
line (while H0'' is high), and for the rest of the line while rendering.

### `OFETCH` OAMDATA write {#Ricoh_2C02_Signal_OFETCH}

From the @ref oam to the @ref sprite_evaluation: a `$OAMDATA` write is being
carried out. It lasts one dot, PCLK to PCLK, and starts after the CPU's write
ends. It steps `OAMADDR`.

### `OMSTEP` Step main OAM counter {#Ricoh_2C02_Signal_OMSTEP}

The @ref sprite_evaluation steps the main OAM counter on it, every other dot
of evaluation.

### `OMFG` Count in fours {#Ricoh_2C02_Signal_OMFG}

The main OAM counter counts in fours instead of ones, so each step lands on
the next sprite's Y byte. It is high while evaluation searches for the next
sprite, and low while a sprite's other three bytes are copied.

### `COPY_OVF` Copying a sprite {#Ricoh_2C02_Signal_COPY_OVF}

From the @ref sprite_evaluation to the @ref sprite_comparator: a sprite's other
three bytes are being copied, so the comparator reports nothing in range
(@ref Ricoh_2C02_Signal_OVZ stays low) and the copied bytes aren't taken for a
Y position.

### `OAMCTR2` Temp OAM full {#Ricoh_2C02_Signal_OAMCTR2}

The temp OAM is full: eight sprites are on the line. The @ref oam also takes it,
to stop writing.

### `SPR_OV` Evaluation stopped {#Ricoh_2C02_Signal_SPR_OV}

Evaluation has stopped, after the 64th sprite or after a ninth sprite on the
line. It isn't the `$PPUSTATUS` overflow flag, which is separate. The @ref oam
takes it as well.

### `OV` Sprite row {#Ricoh_2C02_Signal_OV}

From the @ref sprite_comparator: V minus the sprite's Y position, which is the
row of the sprite the current line falls on. It is eight bits wide, and its
low four bits give the row for the pattern address (@ref pattern_address_register).
The comparator checks it for @ref Ricoh_2C02_Signal_OVZ.

### `OVZ` Sprite on the line {#Ricoh_2C02_Signal_OVZ}

From the @ref sprite_comparator to the @ref sprite_evaluation: the sprite is on
the line, i.e. @ref Ricoh_2C02_Signal_OV is within the sprite's height
(`$PPUCTRL` bit 5). Held low by @ref Ricoh_2C02_Signal_COPY_OVF.

### `PD_FIFO` Load the pattern {#Ricoh_2C02_Signal_PD_FIFO}

From the @ref sprite_evaluation to the @ref object_fifo: the temp OAM slot
being fetched holds a sprite on the line, so its pattern loads into the lane.
Otherwise the lane loads a transparent row. It changes around the third dot of
each sprite fetch.

### `SPR0_EV` Sprite 0 on the line {#Ricoh_2C02_Signal_SPR0_EV}

Sprite 0 is on the line being drawn. Together with @ref Ricoh_2C02_Signal_SPR0HIT
it sets the `$PPUSTATUS` sprite 0 hit flag (@ref sprite_zero_hit).

### `OBJ_RD_ATTR` Read attributes {#Ricoh_2C02_Signal_OBJ_RD_ATTR}

From the @ref object_fifo: load a sprite's attribute byte, on the third dot of
its fetch. The FIFO's `OBJ_RD_X`, `OBJ_RD_A` and `OBJ_RD_B` load the X position
and the two pattern bytes on the fourth, sixth and eighth dots.

### `ZCOL` Sprite colour {#Ricoh_2C02_Signal_ZCOL}

From the @ref object_fifo (via the @ref sprite_lane): the winning sprite
pixel (bits 0-1) and its palette (bits 2-3). The @ref picture_multiplexer
takes it as `OCOL` (@ref Ricoh_2C02_Signal_OCOL).

### `ZPRIO` Sprite priority {#Ricoh_2C02_Signal_ZPRIO}

The winning sprite is in front of the background (attribute bit 5 clear). The
die's `/ZPRIO` is the inverse.

### `SPR0HIT` Sprite 0 pixel {#Ricoh_2C02_Signal_SPR0HIT}

Lane 0 has the pixel, latched during PCLK. With an opaque background pixel and
@ref Ricoh_2C02_Signal_SPR0_EV, it sets the `$PPUSTATUS` sprite 0 hit flag
(@ref sprite_zero_hit).
