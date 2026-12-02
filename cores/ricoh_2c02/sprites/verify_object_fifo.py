"""Tests for the object FIFO (`object_fifo`).

During the sprite fetches (dots 257-320), the test plays the parts of the
temp OAM and VRAM: each sprite's Y, tile, attribute and X bytes come out on
the object bus on the first four dots of its fetch, as the OAM buffer puts
them there, and the two pattern bytes of its row on the pattern bus on the
sixth and eighth dots (already flipped vertically, which the pattern address
register does). `PD_FIFO` is high for the slots the evaluation filled, with
the sprite evaluation's timing.

The pixels on the next line are checked against NESdev's rules ("PPU OAM",
"PPU sprite priority"), with `render` and `check_pixels` from the sprite
unit's testbench: each sprite shows its 8 pixels from its X position, flipped
horizontally if its attribute bit 6 is set, and the lowest slot wins whether
it's in front of the background or not.
"""

import random
from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.sprites.sprite_timing import Ppu
from cores.ricoh_2c02.sprites.verify_sprite_unit import check_pixels, pattern

if TYPE_CHECKING:
    from object_fifo import ObjectFifo as DUT


async def setup(dut: "DUT") -> Ppu:
    ppu = Ppu(dut)
    dut.pattern_enable_PD_FIFO.value = 0
    dut.pattern_data_PD.value = 0
    dut.clip_sprites_CLPO.value = 0
    dut.object_bus_OB.value = 0xFF
    await ppu.start()
    ppu.line, ppu.h = 241, 0
    await ppu.dots(4)
    return ppu


def temp_oam(sprites: list[tuple[int, int, int, int]]) -> list[int]:
    """The temp OAM for up to 8 sprites, the rest $FF."""
    temp = [0xFF] * 32
    for slot, sprite in enumerate(sprites):
        temp[4 * slot:4 * slot + 4] = list(sprite)
    return temp


async def render_line(
    ppu: Ppu, temp: list[int], filled: int, line: int, clip_to: int = 0
) -> tuple[dict[int, tuple[int, int, int]], list[int]]:
    """Run the sprite fetches of `line` from `temp`, with its first `filled`
    slots real, then record the sprite pixels of `line + 1`: (ZCOL, ZPRIO,
    SPR0HIT) for each x. Also returns the dots on which OBJ_RD_ATTR was up
    at the end of `/PCLK`."""
    dut = ppu.dut
    rng = random.Random(line)

    def fetch(watched_line: int, h: int) -> tuple[dict[str, int], dict[str, int]]:
        # The OAM buffer changes during /PCLK: byte k of a slot is on OB from
        # the /PCLK of the fetch's dot k to the PCLK after
        def byte(dot: int) -> int:
            offset = dot - 257
            if watched_line != line or not 0 <= offset < 64 or offset % 8 > 3:
                return 0xFF
            return temp[4 * (offset // 8) + offset % 8]

        pclk = {"object_bus_OB": byte(h - 1)}
        n_pclk = {"object_bus_OB": byte(h)}
        offset = h - 257
        if watched_line != line:
            return pclk, n_pclk
        # PD_FIFO is latched during PCLK once the slot's Y byte has been
        # compared, on the fetch's third dot, and holds into the next slot,
        # whose first dot loads the last slot's second pattern byte
        if 2 <= offset < 66:
            enable = int((offset - 2) // 8 < filled)
            pclk["pattern_enable_PD_FIFO"] = enable
            n_pclk["pattern_enable_PD_FIFO"] = enable
        if 0 <= offset < 64:
            slot = offset // 8
            y, tile, attributes, _ = temp[4 * slot:4 * slot + 4]
            data = rng.randrange(256)
            if offset % 8 in (5, 7):
                row = line - y
                if attributes & 0x80:
                    row = 7 - row
                data = pattern(tile, row & 7, int(offset % 8 == 7))
            pclk["pattern_data_PD"] = data
            n_pclk["pattern_data_PD"] = data
        return pclk, n_pclk

    def clip(watched_line: int, h: int) -> tuple[dict[str, int], dict[str, int]]:
        # The clipper latches CLPO during /PCLK
        def clipped(dot: int) -> int:
            return int(watched_line == line + 1 and 1 <= dot <= clip_to)

        return {"clip_sprites_CLPO": clipped(h - 1)}, {"clip_sprites_CLPO": clipped(h)}

    colors: dict[int, tuple[int, int]] = {}
    lane0: dict[int, int] = {}
    attribute_dots: list[int] = []

    def watch(watched_line: int, h: int):
        # The pixel for x shows from dot x + 1's /PCLK, and SPR0HIT from dot
        # x + 2's PCLK
        if watched_line == line + 1 and 1 <= h <= 257:
            colors[h - 1] = (int(dut.sprite_color_ZCOL.value), int(dut.sprite_in_front_ZPRIO.value))
            lane0[h - 2] = int(dut.sprite_zero_pixel_SPR0HIT.value)
        if watched_line == line and dut.read_attribute_OBJ_RD_ATTR.value == 1:
            attribute_dots.append(h)

    ppu.drive_phases += [fetch, clip]
    ppu.watch.append(watch)
    ppu.line, ppu.h = line, 250
    await ppu.run_to(line + 1, 260)
    ppu.drive_phases.clear()
    ppu.watch.remove(watch)
    pixels = {x: (*colors[x], lane0[x]) for x in range(256)}
    return pixels, attribute_dots


@cocotb.test()
async def test_rendering(dut: "DUT"):
    """Eight sprites, flipped and not, overlapping, in front of and behind
    the background, at both edges."""
    ppu = await setup(dut)
    line = 80
    sprites = [
        (line - 0, 0x10, 0x00, 0),
        (line - 3, 0x21, 0x41, 4),
        (line - 7, 0x32, 0x82, 100),
        (line - 5, 0x43, 0x23, 103),
        (line - 1, 0x54, 0xC0, 250),
        (line - 2, 0x65, 0x01, 255),
        (line - 6, 0x76, 0x22, 160),
        (line - 4, 0x87, 0x03, 163),
    ]
    temp = temp_oam(sprites)
    pixels, attribute_dots = await render_line(ppu, temp, len(sprites), line)
    check_pixels(temp, line, pixels)
    assert attribute_dots == [259 + 8 * slot for slot in range(8)], (
        f"OBJ_RD_ATTR on dots {attribute_dots}"
    )


@cocotb.test()
async def test_rendering_random(dut: "DUT"):
    """Random sprites, 0 to 8 of them."""
    ppu = await setup(dut)
    rng = random.Random(9)
    for line, count in ((20, 0), (60, 3), (120, 8), (180, 5), (230, 8)):
        sprites = [
            (line - rng.randrange(8), rng.randrange(256), rng.randrange(256), rng.randrange(256))
            for _ in range(count)
        ]
        temp = temp_oam(sprites)
        pixels, _ = await render_line(ppu, temp, count, line)
        check_pixels(temp, line, pixels)


@cocotb.test()
async def test_empty_slots(dut: "DUT"):
    """A slot the evaluation didn't fill (PD_FIFO low) is transparent, even
    if its bytes look like a sprite on the line."""
    ppu = await setup(dut)
    line = 100
    sprites = [(line - 2, 0x11, 0x00, 40), (line - 4, 0x22, 0x01, 60)]
    # Slots 2-7 hold sprites on the line, but aren't filled
    temp = temp_oam(sprites + [(line - 1, 0x33, 0x00, 8 * n) for n in range(6)])
    pixels, _ = await render_line(ppu, temp, len(sprites), line)
    check_pixels(temp_oam(sprites), line, pixels)


@cocotb.test()
async def test_clipping(dut: "DUT"):
    """While CLPO is high (the left 8 pixels, when sprites are clipped), no
    sprite pixel shows, and lane 0 doesn't count as having a pixel."""
    ppu = await setup(dut)
    line = 40
    sprites = [(line, 0x10, 0x00, 2), (line - 1, 0x20, 0x01, 6)]
    temp = temp_oam(sprites)
    pixels, _ = await render_line(ppu, temp, len(sprites), line, clip_to=8)
    check_pixels(temp, line, pixels, clip_to=8)
