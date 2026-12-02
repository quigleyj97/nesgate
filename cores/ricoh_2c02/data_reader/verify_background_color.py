"""Tests for the background color (`background_color`).

The testbench plays a scanline's background fetches into the shift
registers, the way VRAM would answer them: the attribute byte on dot 4 of
every 8, the pattern low byte on dot 6 and the high byte on dot 8, for the
two tiles prefetched on dots 321-336 and the 32 fetched on dots 1-256. Then
it checks every pixel against NESdev's rendering rules: pixel `x` of the line
is pixel `(x + fine X) % 8` of tile `(x + fine X) / 8`, bit 7 of the pattern
bytes first, with the palette from the attribute byte's quadrant for the
tile's coarse X and Y.

The pixel for screen x is out during dot `x + 2`: the shift registers start
moving on dot 1, and the output goes through a latch in each phase.
"""

import random
from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.data_reader.fetch_timing import FetchDriver
from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from background_color import BackgroundColor as DUT

PORTS = {
    "H0_DD": "h0_delayed_H0_DD",
    "F_TA": "fetch_tile_a_F_TA",
    "F_TB": "fetch_tile_b_F_TB",
    "FO": "fetch_region_FO",
    "F_AT": "fetch_attribute_F_AT",
}
#: The pixel for screen x is out during dot x + LATENCY
LATENCY = 2


class Line:
    """A scanline's background: 34 tiles (two past the right edge, for fine
    X), starting at coarse X `coarse_x`."""

    def __init__(self, coarse_x: int, coarse_y: int, seed: int):
        rng = random.Random(seed)
        self.coarse_x = coarse_x
        self.coarse_y = coarse_y
        self.low = [rng.randrange(256) for _ in range(34)]
        self.high = [rng.randrange(256) for _ in range(34)]
        self.attributes = [rng.randrange(256) for _ in range(34)]

    def tile_x(self, tile: int) -> int:
        return (self.coarse_x + tile) % 32

    def palette(self, tile: int) -> int:
        quadrant = (self.coarse_y & 2) | (self.tile_x(tile) >> 1) & 1
        return (self.attributes[tile] >> (2 * quadrant)) & 3

    def pixel(self, x: int, fine_x: int) -> int:
        tile, column = divmod(x + fine_x, 8)
        bit = 7 - column
        pattern = (self.low[tile] >> bit) & 1 | ((self.high[tile] >> bit) & 1) << 1
        return pattern | self.palette(tile) << 2


def fetched_tile(h: int) -> int | None:
    """The tile whose bytes VRAM puts out during dot `h`, if any."""
    if 321 <= h <= 336:
        return (h - 321) // 8
    if 1 <= h <= 256:
        return (h - 1) // 8 + 2
    return None


def steps_before(h: int) -> int:
    """How many times coarse X has stepped since the line's dot 321."""
    if h >= 321:
        return 1 if h > 328 else 0
    # It steps at the end of dots 8, 16, ...
    return 2 + (h - 1) // 8 if h > 0 else 2


async def run_line(dut: "DUT", driver: FetchDriver, line: Line, fine_x: int) -> list[int]:
    """Play one scanline from dot 321 through the next line's dot 300, and
    return the output pixel during each dot of the second line."""
    dut.fine_h_FH.value = fine_x
    dut.tile_v_TVO.value = line.coarse_y
    await driver.run_to(321)
    pixels: list[int] = []
    for _ in range(341 - 321 + 300):
        h = driver.h
        dut.tile_h_THO.value = (line.coarse_x + steps_before(h)) % 32
        tile = fetched_tile(h)
        if tile is not None:
            dut.bus_PD_in.value = {4: line.attributes[tile], 6: line.low[tile],
                                   0: line.high[tile]}.get(h % 8, 0xEE)
        await driver.dot()
        if h < 321:
            pixels.append(int(dut.background_color_BGC.value))
    return pixels


async def setup(dut: "DUT") -> FetchDriver:
    clock = PixelClock(dut)
    dut.clip_background_CLPB.value = 0
    dut.bus_PD_in.value = 0
    dut.fine_h_FH.value = 0
    dut.tile_h_THO.value = 0
    dut.tile_v_TVO.value = 0
    await clock.start()
    return FetchDriver(dut, clock, PORTS)


@cocotb.test()
async def test_pixels(dut: "DUT"):
    """Every pixel of a line comes out in order, for every fine X, with its
    tile's palette."""
    driver = await setup(dut)
    for fine_x in range(8):
        line = Line(coarse_x=fine_x * 3, coarse_y=fine_x, seed=fine_x)
        pixels = await run_line(dut, driver, line, fine_x)
        for x in range(256):
            assert pixels[x + LATENCY] == line.pixel(x, fine_x), (
                f"Fine X {fine_x}, pixel {x}: {pixels[x + LATENCY]}, expected {line.pixel(x, fine_x)}"
            )


@cocotb.test()
async def test_clip(dut: "DUT"):
    """CLPB clears the pixel to 0, from the PCLK after it changes."""
    driver = await setup(dut)
    # Every fetch reads $FF: every pixel is color 15
    dut.bus_PD_in.value = 0xFF
    await driver.run_to(321)
    await driver.run_to(40)
    assert dut.background_color_BGC.value == 15, "Pixels not set"
    dut.clip_background_CLPB.value = 1
    await driver.clock.dot()
    assert dut.background_color_BGC.value == 0, "Not cleared"
    dut.clip_background_CLPB.value = 0
    await driver.clock.dot()
    assert dut.background_color_BGC.value == 15, "Still cleared"
