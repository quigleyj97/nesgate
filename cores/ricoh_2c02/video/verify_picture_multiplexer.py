"""Tests for the picture multiplexer (`picture_multiplexer`).

Each dot, the multiplexer turns the background's and the sprite's pixels into
a palette address, following NESdev's priority table: a transparent pixel
(pattern 0) loses to an opaque one, and when both are opaque the sprite's
priority bit decides. Sprites use the palettes at `$3F10`. When both are
transparent, the address is the colour on the EXT pins, which a stock console
grounds, so it shows the backdrop at `$3F00`. A direct colour (the VRAM
address while rendering is off and it points into the palette) overrides all
of them.

A dot's pixels give its palette address from the next dot. The EXT pins'
colour for a dot is sampled at the start of the next one: a master PPU's pads
latch each dot's colour during its `/PCLK`, and hold it through the next PCLK.
"""

import random
from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from picture_multiplexer import PictureMultiplexer as DUT

#: A dot's inputs: background colour, sprite colour, sprite in front, EXT
Pixel = tuple[int, int, int, int]


def expected_address(background: int, sprite: int, in_front: int, ext: int) -> int:
    """The palette address NESdev's priority table gives."""
    background_opaque = background & 3 != 0
    sprite_opaque = sprite & 3 != 0
    if not background_opaque and not sprite_opaque:
        return ext
    if sprite_opaque and (in_front or not background_opaque):
        return 0x10 | sprite
    return background


async def setup(dut: "DUT") -> PixelClock:
    clock = PixelClock(dut)
    dut.background_color_BGC.value = 0
    dut.sprite_color_ZCOL.value = 0
    dut.sprite_priority_ZPRIO.value = 0
    dut.ext_in_EXT_IN.value = 0
    dut.tile_h_THO.value = 0
    dut.direct_color_TH_MUX.value = 0
    await clock.start()
    await clock.run(2)
    return clock


async def stream(dut: "DUT", clock: PixelClock, pixels: list[Pixel]) -> list[int]:
    """Present one pixel a dot, and return the palette address read at the
    end of each following dot."""
    addresses: list[int] = []

    def record(phase: str, _: int):
        if phase == "n_pclk":
            addresses.append(int(dut.palette_address_PAL.value))

    clock.monitors.append(record)
    previous_ext = 0
    for background, sprite, in_front, ext in pixels + [(0, 0, 0, 0)]:
        dut.background_color_BGC.value = background
        dut.sprite_color_ZCOL.value = sprite
        dut.sprite_priority_ZPRIO.value = in_front
        dut.ext_in_EXT_IN.value = previous_ext
        previous_ext = ext
        await clock.dot()
    clock.monitors.remove(record)
    return addresses[1:]


@cocotb.test()
async def test_priority_table(dut: "DUT"):
    """Every combination of opacity and priority picks the pixel NESdev's
    priority table does, a new pixel every dot."""
    clock = await setup(dut)
    pixels: list[Pixel] = [
        (background, sprite, in_front, 0)
        for background in (0x0, 0x1, 0x6, 0xB, 0xC, 0xF)
        for sprite in (0x0, 0x2, 0x7, 0x9, 0xC, 0xF)
        for in_front in (0, 1)
    ]
    addresses = await stream(dut, clock, pixels)
    for pixel, address in zip(pixels, addresses, strict=True):
        assert address == expected_address(*pixel), f"{pixel} gave ${0x3F00 + address:04X}"


@cocotb.test()
async def test_random_pixels(dut: "DUT"):
    """A random stream of pixels, including colours from the EXT pins."""
    clock = await setup(dut)
    rng = random.Random(2)
    pixels: list[Pixel] = [
        (rng.randrange(16), rng.randrange(16), rng.randrange(2), rng.randrange(16))
        for _ in range(300)
    ]
    addresses = await stream(dut, clock, pixels)
    for pixel, address in zip(pixels, addresses, strict=True):
        assert address == expected_address(*pixel), f"{pixel} gave ${0x3F00 + address:04X}"


@cocotb.test()
async def test_backdrop(dut: "DUT"):
    """With the EXT pins grounded, a dot where both pixels are transparent
    shows the backdrop, `$3F00`, whatever palettes they use."""
    clock = await setup(dut)
    pixels: list[Pixel] = [(0x0, 0x0, 0, 0), (0xC, 0x8, 1, 0), (0x4, 0xC, 0, 0)]
    assert await stream(dut, clock, pixels) == [0, 0, 0]


@cocotb.test()
async def test_ext_output(dut: "DUT"):
    """The EXT pins get the low four bits of each dot's palette address in
    master mode. A transparent dot outputs entry 0 of the background's
    palette."""
    clock = await setup(dut)
    outputs: list[int] = []

    def record(phase: str, _: int):
        if phase == "n_pclk":
            outputs.append(int(dut.ext_out_EXT_OUT.value))

    clock.monitors.append(record)
    pixels: list[Pixel] = [(0x6, 0x0, 0, 0), (0x5, 0xB, 1, 0), (0x5, 0xB, 0, 0), (0xC, 0x8, 0, 0)]
    for background, sprite, in_front, _ in pixels:
        dut.background_color_BGC.value = background
        dut.sprite_color_ZCOL.value = sprite
        dut.sprite_priority_ZPRIO.value = in_front
        await clock.dot()
    assert outputs == [0x6, 0xB, 0x5, 0xC]


@cocotb.test()
async def test_direct_color(dut: "DUT"):
    """While the VRAM address points into the palette with rendering off, the
    palette address is the address's low five bits, whatever the pixels."""
    clock = await setup(dut)
    dut.background_color_BGC.value = 0x7
    dut.sprite_color_ZCOL.value = 0x3
    dut.sprite_priority_ZPRIO.value = 1
    dut.direct_color_TH_MUX.value = 1
    for address in range(32):
        dut.tile_h_THO.value = address
        await clock.dot()
        assert dut.palette_address_PAL.value == address, f"Showed ${dut.palette_address_PAL.value}"
    dut.direct_color_TH_MUX.value = 0
    await clock.run(2)
    assert dut.palette_address_PAL.value == 0x13, "Didn't go back to the pixels"
