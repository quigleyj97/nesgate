"""Tests for one lane of the object FIFO (`sprite_lane`).

NESdev "PPU rendering": during the sprite fetches each of the eight sprite
slots is loaded with the sprite's attributes, X position and the two pattern
bytes of its row. Then, as the line is drawn, its X position counts down, and
once it reaches 0 the lane shifts out its 8 pixels, the high bit first.

The lane sees the FIFO's control signals, which this test makes the way the
FIFO does:

- The `OBJ_RD` strobes and `lane_select` change during `/PCLK` and load the
  lane during the PCLK after.
- The start of the line (`start_ZH`) is high from dot 0's `/PCLK` to dot 1's
  PCLK, and `VIS` during dots 1-256.
- The pixel for screen x shows from dot x + 1's `/PCLK`, so it's sampled at
  the end of that phase. The FIFO's priority encoder only takes a lane's
  pixel while the lane is enabled (`EN`), so that's the pixel shown.
"""

import random
from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from sprite_lane import SpriteLane as DUT

STROBES = ("read_attribute_OBJ_RD_ATTR", "read_x_OBJ_RD_X", "read_a_OBJ_RD_A", "read_b_OBJ_RD_B")


async def setup(dut: "DUT") -> PixelClock:
    clock = PixelClock(dut)
    dut.lane_select.value = 0
    for strobe in STROBES:
        getattr(dut, strobe).value = 0
    dut.start_ZH.value = 0
    dut.visible_VIS.value = 0
    dut.pattern_T.value = 0
    dut.object_bus_OB.value = 0
    await clock.start()
    await clock.run(2)
    return clock


async def load(clock: PixelClock, strobe: str, value: int, select: int = 1):
    """Load one byte: the strobe and the lane select from a `/PCLK`, and the
    byte on the bus from then until the PCLK after."""
    bus = "pattern_T" if strobe in STROBES[2:] else "object_bus_OB"
    await clock.dot(n_pclk={strobe: 1, "lane_select": select, bus: value})
    await clock.dot(pclk={strobe: 1, bus: value})
    await clock.dot()


async def load_sprite(clock: PixelClock, attributes: int, x: int, low: int, high: int, select: int = 1):
    await load(clock, STROBES[0], attributes, select)
    await load(clock, STROBES[1], x, select)
    await load(clock, STROBES[2], low, select)
    await load(clock, STROBES[3], high, select)


async def draw_line(clock: PixelClock) -> list[tuple[int, int, int, int]]:
    """Run a line from dot 0; returns (pixel shown, palette, in front,
    enabled) for each screen x."""
    dut = clock.dut
    seen: list[tuple[int, int, int, int]] = []

    def sample(phase: str, dot: int):
        if phase == "n_pclk" and 1 <= dot - start <= 256:
            enabled = int(dut.enabled_EN.value)
            seen.append((
                int(dut.pixel_ZCOL.value) if enabled else 0, int(dut.palette_ZCOL.value),
                int(dut.in_front_ZPRIO.value), enabled,
            ))

    start = clock.dots
    clock.monitors.append(sample)
    await clock.dot(n_pclk={"start_ZH": 1})
    await clock.dot(pclk={"start_ZH": 1, "visible_VIS": 1}, n_pclk={"visible_VIS": 1})
    for _ in range(255):
        await clock.dot(pclk={"visible_VIS": 1}, n_pclk={"visible_VIS": 1})
    clock.monitors.remove(sample)
    await clock.run(4)
    return seen


def expected_pixel(x: int, left: int, low: int, high: int) -> int:
    column = x - left
    if not 0 <= column < 8:
        return 0
    bit = 7 - column
    return ((high >> bit) & 1) << 1 | ((low >> bit) & 1)


@cocotb.test()
async def test_pixels(dut: "DUT"):
    """The lane shows its 8 pixels from its X position, high bit first, with
    its palette and priority, at the left edge, the right edge and between."""
    clock = await setup(dut)
    rng = random.Random(6)
    for left in (0, 1, 7, 8, 100, 248, 250, 255):
        low, high = rng.randrange(256), rng.randrange(256)
        palette, behind = rng.randrange(4), rng.randrange(2)
        # Every attribute bit but 0, 1 and 5 set, which the lane ignores
        attributes = 0xDC | (behind << 5) | palette
        await load_sprite(clock, attributes, left, low, high)
        line = await draw_line(clock)
        for x, (pixel, got_palette, in_front, _) in enumerate(line):
            want = expected_pixel(x, left, low, high)
            assert pixel == want, f"X={left}: pixel {pixel} at x={x}, expected {want}"
            assert got_palette == palette, f"X={left}: palette {got_palette} at x={x}"
            assert in_front == 1 - behind, f"X={left}: priority {in_front} at x={x}"


@cocotb.test()
async def test_enabled_from_x(dut: "DUT"):
    """The lane is enabled from its X position to the end of the line."""
    clock = await setup(dut)
    for left in (0, 5, 200):
        await load_sprite(clock, 0, left, 0xFF, 0x00)
        line = await draw_line(clock)
        enabled = [x for x, sample in enumerate(line) if sample[3]]
        assert enabled == list(range(left, 256)), f"X={left}: enabled at {enabled[:3]}..."


@cocotb.test()
async def test_select(dut: "DUT"):
    """A lane only loads while it's selected: loads for another lane leave
    it as it was."""
    clock = await setup(dut)
    await load_sprite(clock, 0x02, 16, 0xF0, 0x0F)
    await load_sprite(clock, 0x21, 40, 0xAA, 0x55, select=0)
    line = await draw_line(clock)
    for x, (pixel, palette, in_front, _) in enumerate(line):
        assert pixel == expected_pixel(x, 16, 0xF0, 0x0F), f"x={x}: pixel {pixel}"
        assert (palette, in_front) == (2, 1), f"x={x}: attributes changed"


@cocotb.test()
async def test_once_per_line(dut: "DUT"):
    """A sprite shows once: a second line without a reload is transparent,
    since the pattern has been shifted out."""
    clock = await setup(dut)
    await load_sprite(clock, 0, 30, 0xFF, 0xFF)
    first = await draw_line(clock)
    assert [x for x, s in enumerate(first) if s[0]] == list(range(30, 38))
    second = await draw_line(clock)
    assert not any(s[0] for s in second), "The sprite showed again"
