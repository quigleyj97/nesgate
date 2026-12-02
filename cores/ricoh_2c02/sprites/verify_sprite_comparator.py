"""Tests for the sprite comparator (`sprite_comparator`).

NESdev "PPU sprite evaluation": a sprite is on a line when the line minus its
Y position is 0-7, or 0-15 for 8x16 sprites, and that difference is the row
of the sprite the line shows. The comparator gets the Y position from the
object bus, latched during PCLK.
"""

import random
from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from sprite_comparator import SpriteComparator as DUT

#: Lines to try every Y position against: both ends of the picture, around
#: the 127/128 boundary where a borrow out of bit 7 hides, and some at random
LINES = [0, 1, 7, 8, 15, 16, 100, 126, 127, 128, 129, 200, 238, 239, 240, 255]


async def setup(dut: "DUT") -> PixelClock:
    clock = PixelClock(dut)
    dut.object_bus_OB.value = 0xFF
    dut.v_in.value = 0
    dut.tall_sprites_O8_16.value = 0
    dut.copying_COPY_OVF.value = 0
    await clock.start()
    await clock.dot()
    return clock


async def compare(clock: PixelClock, y: int) -> tuple[int, int]:
    """Put `y` on the object bus for a dot; returns the row and whether
    it's in range, at the end of the dot."""
    await clock.dot(pclk={"object_bus_OB": y})
    dut = clock.dut
    return int(dut.row_OV.value), int(dut.in_range_OVZ.value)


@cocotb.test()
async def test_in_range(dut: "DUT"):
    """For every Y position against a spread of lines, in both sprite sizes,
    the row is the line minus Y, and the sprite is in range exactly when
    that's 0-7 (or 0-15)."""
    clock = await setup(dut)
    rng = random.Random(5)
    lines = LINES + rng.sample(range(256), 8)
    for tall in (0, 1):
        dut.tall_sprites_O8_16.value = tall
        height = 16 if tall else 8
        for line in lines:
            dut.v_in.value = line
            for y in range(256):
                row, in_range = await compare(clock, y)
                assert row == (line - y) & 0xFF, f"V={line} Y={y}: row {row}"
                want = int(0 <= line - y < height)
                assert in_range == want, f"V={line} Y={y} 8x{height}: in range {in_range}"


@cocotb.test()
async def test_copying(dut: "DUT"):
    """While a sprite's other bytes are being copied, nothing is in range."""
    clock = await setup(dut)
    dut.v_in.value = 50
    dut.copying_COPY_OVF.value = 1
    for y in range(40, 60):
        _, in_range = await compare(clock, y)
        assert in_range == 0, f"Y={y} in range while copying"
    dut.copying_COPY_OVF.value = 0
    assert (await compare(clock, 47))[1] == 1


@cocotb.test()
async def test_latched_in_pclk(dut: "DUT"):
    """The Y position is the one on the bus during PCLK: the bus changing
    during `/PCLK` doesn't change the result."""
    clock = await setup(dut)
    dut.v_in.value = 90
    await clock.dot(pclk={"object_bus_OB": 88}, n_pclk={"object_bus_OB": 10})
    assert dut.row_OV.value == 2
    assert dut.in_range_OVZ.value == 1
