"""Tests for the H/V decoder (`hv_decoder`).

Each row is checked over every dot and line the counters reach, against the
dots and lines NESdev documents for whatever the row starts or stops. The
timing generator latches most rows twice, so their outputs are high one dot
after the row: NESdev's cycles 1-64 for the secondary OAM clear are row 8's
dots 0-63.

The rows that time the video signal are checked against NESdev's "NTSC
video" page, whose dot N is the timing generator's N + 3 (see
`verify_frame_timing.py`), less the dot the latches add: so NESdev's
`video_row(dot) = dot + 2`. Where NESdev says nothing about a row, the range
comes from the name of its node in Visual 2C02.
"""

from collections.abc import Callable
from typing import TYPE_CHECKING

import cocotb
from cocotb.triggers import Timer

if TYPE_CHECKING:
    from hv_decoder import HvDecoder as DUT

DOTS_PER_LINE = 341
LINES_PER_FRAME = 262


def video_row(dot: int) -> int:
    """The H count that a row must match for its signal to come out at
    NESdev's NTSC video dot `dot`."""
    return dot + 2


#: Each H row's expected output, given the dot, VB and BLNK
H_ROWS: dict[int, Callable[[int, int, int], bool]] = {
    # The front porch flip-flop, which makes the VSync serrations: reset at
    # the pulse (277), set at the serration (254)
    0: lambda h, vb, blnk: h == video_row(277),
    1: lambda h, vb, blnk: h == video_row(254),
    # S/EV, Visual 2C02 "hpos_eq_65_and_rendering"
    2: lambda h, vb, blnk: h == 65 and not blnk,
    # 3 and 4 make the clip area, the left 8 pixels, outside VBlank. Row 3
    # doesn't decode H8 (checked below).
    4: lambda h, vb, blnk: h < 256 and not vb,
    # The odd frame skip, from dot 339 of the pre-render line
    5: lambda h, vb, blnk: h == 339 and not blnk,
    # /EVAL: the end of the secondary OAM clear (cycle 64) and of sprite
    # evaluation (256)
    6: lambda h, vb, blnk: h == 63 and not blnk,
    7: lambda h, vb, blnk: h == 255 and not blnk,
    # Secondary OAM clear, cycles 1-64
    8: lambda h, vb, blnk: h < 64 and not blnk,
    # Sprite fetches, cycles 257-320
    9: lambda h, vb, blnk: 256 <= h < 320 and not blnk,
    # Pixels, cycles 1-256 of the visible lines
    10: lambda h, vb, blnk: h < 256 and not vb and not blnk,
    # Name table, attribute, pattern low and high bytes at cycles 1-2, 3-4,
    # 5-6 and 7-8 of each 8
    11: lambda h, vb, blnk: h % 8 in (0, 1) and not blnk,
    16: lambda h, vb, blnk: h % 8 in (2, 3),
    13: lambda h, vb, blnk: h % 8 in (4, 5),
    12: lambda h, vb, blnk: h % 8 in (6, 7),
    # The background fetch region, cycles 321-336 and 1-256
    14: lambda h, vb, blnk: 320 <= h < 336 and not blnk,
    15: lambda h, vb, blnk: h < 256 and not blnk,
    # The back porch flip-flop: set at the front porch (268), reset at the
    # pulse before the left border (326)
    17: lambda h, vb, blnk: h == video_row(268),
    18: lambda h, vb, blnk: h == video_row(326),
    # The HBlank flip-flop: hsync, 25 dots from 277, which is also the
    # vertical scroll copy's dots 280-304
    19: lambda h, vb, blnk: h == video_row(277),
    20: lambda h, vb, blnk: h == video_row(277 + 25),
    # The color burst flip-flop: 15 dots from 306
    21: lambda h, vb, blnk: h == video_row(306 + 15),
    22: lambda h, vb, blnk: h == video_row(306),
    # The last dot of a line, 340
    23: lambda h, vb, blnk: h == DOTS_PER_LINE - 1,
}

#: Each V row's expected output, given the line
V_ROWS: dict[int, Callable[[int], bool]] = {
    # VSync, from the hsync of line 244 to the hsync of line 247
    0: lambda v: v == 247,
    1: lambda v: v == 244,
    # The end of the frame, and the start of the next picture, on line 261
    2: lambda v: v == 261,
    # The end of the picture's bottom border, on line 241
    3: lambda v: v == 241,
    # The VBlank flag is set on line 241
    4: lambda v: v == 241,
    # VBlank lasts from line 240 to the start of line 0
    5: lambda v: v == 0,
    6: lambda v: v == 240,
    # Rendering resumes on the pre-render line, where the flags are cleared
    7: lambda v: v == 261,
    8: lambda v: v == 261,
}


def bit(vector, index: int) -> int:
    return int(str(vector)[-1 - index])


@cocotb.test()
async def test_h_rows(dut: "DUT"):
    """Every H row, for every dot of a line, in and out of VBlank, rendering
    or not."""
    dut.v_in.value = 0
    wrong: list[str] = []
    row3: set[int] = set()
    for vb in (0, 1):
        for blnk in (0, 1):
            dut.vblank_VB.value = vb
            dut.blank_BLNK.value = blnk
            for h in range(DOTS_PER_LINE):
                dut.h_in.value = h
                await Timer(1, unit="ns")
                rows = dut.h_rows_HPLA.value
                for row, expected in H_ROWS.items():
                    if bit(rows, row) != int(expected(h, vb, blnk)):
                        wrong.append(f"row {row} at H={h} VB={vb} BLNK={blnk}")
                if bit(rows, 3):
                    row3.add(h)
    assert not wrong, wrong[:20]
    # The clip area is dots 0-7 of the visible part of the line (plus the
    # latch delay, cycles 1-8)
    assert row3 & set(range(256)) == set(range(8))


@cocotb.test()
async def test_v_rows(dut: "DUT"):
    """Every V row, for every line of a frame."""
    dut.h_in.value = 0
    dut.vblank_VB.value = 0
    dut.blank_BLNK.value = 0
    wrong: list[str] = []
    for v in range(LINES_PER_FRAME):
        dut.v_in.value = v
        await Timer(1, unit="ns")
        rows = dut.v_rows_VPLA.value
        for row, expected in V_ROWS.items():
            if bit(rows, row) != int(expected(v)):
                wrong.append(f"row {row} at V={v}")
    assert not wrong, wrong


@cocotb.test()
async def test_v_rows_ignore_h(dut: "DUT"):
    """The V rows depend on V alone."""
    dut.v_in.value = 241
    dut.vblank_VB.value = 1
    dut.blank_BLNK.value = 1
    seen = set()
    for h in range(0, DOTS_PER_LINE, 7):
        dut.h_in.value = h
        await Timer(1, unit="ns")
        seen.add(str(dut.v_rows_VPLA.value))
    assert len(seen) == 1
