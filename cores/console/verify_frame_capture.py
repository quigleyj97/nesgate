"""Tests for the frame capture (`frame_capture`).

The testbench plays the 2C02's video outputs, dot by dot, with NESdev's NTSC
timing as the 2C02 core produces it (`verify_ricoh_2c02.py` and
`ppu_timing_generator.vhdl`):

- 341 dots a line, 262 lines a frame, 8 metaclocks a dot (four `CLK`
  cycles, one metaclock per half), with the colour and the sync changing on
  dot boundaries. On every other frame the pre-render line (261) is a dot
  short, as it is while rendering.
- Pixel `x` of picture line `y` (0-239) is shown at dot `x` + 4 of line `y`.
  Every other dot shows a colour that isn't in the picture.
- Sync is high for dots 280-304 of each line, and on lines 244-246 it's
  inverted: high from dot 280 to dot 256 of the next line.

Each picture is random, so a pixel written to the wrong place, or a dot
sampled from the wrong colour, shows up.
"""

import random
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

if TYPE_CHECKING:
    from frame_capture import FrameCapture as DUT

METACLOCK_NS = 2
DOT_NS = 8 * METACLOCK_NS
DOTS = 341
LINES = 262
PICTURE_LINES = 240
#: Pixel x is shown at dot x + PIXEL_DOT
PIXEL_DOT = 4
SYNC_START, SYNC_END = 280, 305
VSYNC_LINES = (244, 245, 246)
#: On the line after a VSync line, the sync lasts until this dot
VSYNC_END = 257

Picture = list[list[int]]


def sync(line: int, dot: int) -> int:
    if dot >= SYNC_START and line in VSYNC_LINES:
        return 1
    if dot < VSYNC_END and line - 1 in VSYNC_LINES:
        return 1
    return int(SYNC_START <= dot < SYNC_END)


class PpuModel:
    """Plays frames of the 2C02's outputs, from `first_line`."""

    def __init__(self, dut: "DUT", rng: random.Random):
        self.dut = dut
        self.rng = rng
        #: The pictures played, in order, starting with the frame the model
        #: started partway through
        self.pictures: list[Picture] = []

    def picture(self) -> Picture:
        return [[self.rng.randrange(64) for _ in range(256)] for _ in range(PICTURE_LINES)]

    async def play(self, frames: int, first_line: int):
        dut = self.dut
        for frame in range(frames):
            picture = self.picture()
            self.pictures.append(picture)
            # Odd frames skip the pre-render line's last dot
            short = frame % 2 == 0
            for line in range(first_line if frame == 0 else 0, LINES):
                dots = DOTS - 1 if short and line == LINES - 1 else DOTS
                for dot in range(dots):
                    dut.sync_level.value = sync(line, dot)
                    x = dot - PIXEL_DOT
                    if line < PICTURE_LINES and 0 <= x < 256:
                        dut.pixel_color.value = picture[line][x]
                    else:
                        dut.pixel_color.value = self.rng.randrange(64)
                    await Timer(DOT_NS, unit="ns")


async def record(dut: "DUT", writes: list[tuple[int, int]]):
    """Record every write the capture makes, as (address, colour)."""
    while True:
        await RisingEdge(dut.write_enable)
        await ReadOnly()
        while int(dut.write_enable.value):
            writes.append((int(dut.write_address.value), int(dut.write_data.value)))
            await RisingEdge(dut.metaclock)
            await ReadOnly()


@cocotb.test()
async def test_frames(dut: "DUT"):
    """Starting partway through a frame, at an odd metaclock, nothing is
    written until vertical sync, and then every line of each picture is
    written whole, in order, including after a short pre-render line."""
    rng = random.Random(2)
    dut.sync_level.value = 0
    dut.pixel_color.value = 0
    cocotb.start_soon(Clock(dut.metaclock, METACLOCK_NS, unit="ns").start())
    # Start 3 metaclocks into a dot, on a falling edge
    for _ in range(4):
        await FallingEdge(dut.metaclock)
    model = PpuModel(dut, rng)
    writes: list[tuple[int, int]] = []
    cocotb.start_soon(record(dut, writes))
    await model.play(frames=3, first_line=100)
    await Timer(DOT_NS, unit="ns")

    assert int(dut.locked.value) == 1, "Never locked"
    # The first frame's picture lines were before its VSync, so only the
    # next two frames are written
    expected = [
        (line << 8 | x, picture[line][x])
        for picture in model.pictures[1:]
        for line in range(PICTURE_LINES)
        for x in range(256)
    ]
    assert len(writes) == len(expected), f"{len(writes)} writes, not {len(expected)}"
    wrong = [
        f"#{n}: ({got[0] >> 8},{got[0] & 0xFF})={got[1]:#04x}, not ({want[0] >> 8},{want[0] & 0xFF})={want[1]:#04x}"
        for n, (got, want) in enumerate(zip(writes, expected))
        if got != want
    ]
    assert not wrong, f"{len(wrong)} wrong writes, first: " + "; ".join(wrong[:6])
