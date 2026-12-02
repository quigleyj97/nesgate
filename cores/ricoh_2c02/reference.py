"""A reference renderer for the chip-level tests, written from the NESdev
Wiki's description of what a frame looks like, not from the PPU's circuits.

It renders a frame whose registers don't change while it's drawn: the scroll
comes from t and fine X at the start of the frame, as $PPUSCROLL/$PPUCTRL left them.
The result is the 6-bit palette entry of each of the 256x240 pixels, the
value the PPU looks up in its palette RAM, before greyscale and emphasis.

The rules it follows (NESdev "PPU rendering", "PPU scrolling", "PPU OAM",
"PPU sprite priority", "PPU attribute tables"):

- The background is the 64x60-tile plane of the four nametables, scrolled by
  t and fine X. Each 16x16 area takes its palette from the attribute byte.
- $PPUMASK bits 1 and 2 clip the background and sprites in the left 8 pixels;
  bits 3 and 4 enable them.
- A sprite whose OAM Y is `y` covers scanlines `y + 1` to `y + 8` (or 16).
  Only the first eight in OAM order on a scanline are drawn, and the lowest
  OAM index wins where they overlap, even if it's behind the background.
- A sprite pixel shows where it's opaque and either it's in front of the
  background (attribute bit 5 clear) or the background pixel is transparent.
- Colour 0 of every palette is the backdrop, $3F00 (the sprite palettes'
  entry 0 mirrors it).
- Sprite 0 hits on the first pixel where an opaque sprite 0 pixel overlaps an
  opaque background pixel, both enabled and unclipped, but never at x = 255.
"""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Frame:
    #: pixels[y][x] is the 6-bit palette RAM entry shown at (x, y)
    pixels: list[list[int]]
    #: Where sprite 0 first hit, as (x, y), or None
    sprite0_hit: tuple[int, int] | None
    #: The scanlines on which more than eight sprites were in range
    overflow_lines: list[int]


def palette_entry(palette: bytes, index: int) -> int:
    """Look up the palette RAM, with $3F10/$3F14/$3F18/$3F1C mirroring
    $3F00/$3F04/$3F08/$3F0C."""
    if index & 0x13 == 0x10:
        index &= 0x0F
    return palette[index] & 0x3F


def render(
    peek: Callable[[int], int],
    palette: bytes,
    oam: bytes,
    ctrl: int,
    mask: int,
    t: int,
    fine_x: int,
) -> Frame:
    """Render a frame. `peek` reads VRAM ($0000-$2FFF, mirrored as the
    cartridge decodes it), `palette` is the 32 bytes of palette RAM, `oam` the
    256 bytes of OAM, `ctrl` and `mask` the values of $PPUCTRL and $PPUMASK, and `t`
    and `fine_x` the scroll registers."""
    background_table = 0x1000 if ctrl & 0x10 else 0
    sprite_table = 0x1000 if ctrl & 0x08 else 0
    tall = bool(ctrl & 0x20)
    height = 16 if tall else 8
    show_background = bool(mask & 0x08)
    show_sprites = bool(mask & 0x10)
    background_left = bool(mask & 0x02)
    sprites_left = bool(mask & 0x04)

    coarse_x = t & 0x1F
    coarse_y = (t >> 5) & 0x1F
    fine_y = (t >> 12) & 7
    table_x = (t >> 10) & 1
    table_y = (t >> 11) & 1

    pixels: list[list[int]] = []
    hit: tuple[int, int] | None = None
    overflow: list[int] = []

    for y in range(240):
        # The background row: the vertical position wraps every 240 pixels
        # into the next nametable down (a coarse Y of 30 or 31 never happens
        # when t starts below 30).
        world_y = coarse_y * 8 + fine_y + y
        nt_y = (table_y + world_y // 240) & 1
        row_y = world_y % 240
        background: list[int] = []
        for x in range(256):
            world_x = coarse_x * 8 + fine_x + x
            nt_x = (table_x + world_x // 256) & 1
            col_x = world_x % 256
            base = 0x2000 | (nt_y << 11) | (nt_x << 10)
            tile = peek(base | ((row_y // 8) << 5) | (col_x // 8))
            attribute = peek(base | 0x3C0 | ((row_y // 32) << 3) | (col_x // 32))
            shift = ((row_y // 16) & 1) * 4 + ((col_x // 16) & 1) * 2
            pal = (attribute >> shift) & 3
            address = background_table | (tile << 4) | (row_y & 7)
            bit = 7 - (col_x & 7)
            pixel = ((peek(address) >> bit) & 1) | (((peek(address | 8) >> bit) & 1) << 1)
            if not show_background or (x < 8 and not background_left):
                pixel = 0
            background.append((pal << 2) | pixel if pixel else 0)

        # Sprites in range of this scanline, first eight in OAM order
        in_range = [
            n for n in range(64)
            if 0 <= y - (oam[4 * n] + 1) < height
        ]
        if len(in_range) > 8:
            overflow.append(y)
        # No sprites are drawn on scanline 0: they'd have been evaluated on
        # the pre-render line, which doesn't evaluate
        selected = in_range[:8] if y > 0 else []

        row: list[int] = []
        for x in range(256):
            colour = background[x]
            sprite_pixel = 0
            for n in selected:
                sprite_y, tile, attributes, sprite_x = oam[4 * n : 4 * n + 4]
                column = x - sprite_x
                if not 0 <= column < 8:
                    continue
                line = y - (sprite_y + 1)
                if attributes & 0x80:
                    line = height - 1 - line
                if attributes & 0x40:
                    column = 7 - column
                if tall:
                    table = 0x1000 if tile & 1 else 0
                    tile_index = (tile & 0xFE) + (line >> 3)
                else:
                    table = sprite_table
                    tile_index = tile
                address = table | (tile_index << 4) | (line & 7)
                bit = 7 - column
                pixel = ((peek(address) >> bit) & 1) | (((peek(address | 8) >> bit) & 1) << 1)
                if not show_sprites or (x < 8 and not sprites_left):
                    pixel = 0
                if not pixel:
                    continue
                if n == 0 and background[x] & 3 and x != 255 and hit is None:
                    hit = (x, y)
                sprite_pixel = 0x10 | ((attributes & 3) << 2) | pixel
                if attributes & 0x20 and background[x] & 3:
                    sprite_pixel = 0
                    # The front-most opaque sprite still hides the ones
                    # behind it, even when the background wins
                    colour = background[x]
                break
            if sprite_pixel:
                colour = sprite_pixel
            row.append(palette_entry(palette, colour))
        pixels.append(row)

    return Frame(pixels, hit, overflow)
