"""Tests for the frame timing loop (`frame_timing`): the H/V counters, their
decoders and the timing generator, checked against NESdev's frame timing.

The expected values come from the NESdev Wiki's "PPU rendering", "PPU
scrolling" and "NTSC video" pages, and, for the few signals NESdev doesn't
describe, from the node names in Visual 2C02, which give each one's range of
dots.

Dots are sampled at the end of each PCLK phase. A dot is numbered by the H
count, so dot N here is NESdev's cycle N. Most outputs are a decoder row
latched twice, and so high one dot after the dots their row matches:
`I_OAM2` is high during dots 1-64 because the row matches 0-63.

NESdev's "NTSC video" page numbers the video signal's dots so that the active
picture starts at dot 1: its dot N is the timing generator's dot N + 3, since
the timing generator runs ahead of the picture it frames. Every boundary of
every segment matches the page at that one offset.

The PPU's pixel clock is driven by two GPI clocks here, rather than
`ppu_clock.PixelClock`, so that whole frames run in a few seconds.
"""

from itertools import pairwise
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import Edge, FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

if TYPE_CHECKING:
    from frame_timing import FrameTiming as DUT

#: The metaclock's period, in ns
METACLOCK_PERIOD = 2
#: A dot, in ns: each phase is four metaclock cycles
DOT = 8 * METACLOCK_PERIOD
DOTS_PER_LINE = 341
LINES_PER_FRAME = 262
DOTS_PER_FRAME = DOTS_PER_LINE * LINES_PER_FRAME
#: NESdev's NTSC video dot N is the timing generator's N + VIDEO_OFFSET
VIDEO_OFFSET = 3


async def setup(dut: "DUT", black: int = 0, clip: int = 0):
    """Reset, start the pixel clock, and run to the first pre-render line.

    Reset clears the counters, but not the VBlank and BLNK flip-flops: if
    reset comes during VBlank, BLNK stays high until the next pre-render
    line clears it, so a test can only count on rendering from there."""
    dut.reset_RES.value = 1
    dut.black_BLACK.value = black
    dut.clip_objects_OBCLIP.value = clip
    dut.clip_background_BGCLIP.value = clip
    cocotb.start_soon(Clock(dut.metaclock, METACLOCK_PERIOD, unit="ns").start())
    # The phases change on the metaclock's falling edge, away from the
    # sampling edge
    await FallingEdge(dut.metaclock)
    cocotb.start_soon(Clock(dut.pclk, DOT, unit="ns").start(start_high=True))
    cocotb.start_soon(Clock(dut.n_pclk, DOT, unit="ns").start(start_high=False))
    for _ in range(4):
        await RisingEdge(dut.n_pclk)
    dut.reset_RES.value = 0
    await seek_line(dut, 261)


def position(dut: "DUT") -> tuple[int, int]:
    return int(dut.v_out.value), int(dut.h_out.value)


async def seek_line(dut: "DUT", line: int):
    """Wait for the start of `line`: the PCLK of its dot 0."""
    while True:
        await Edge(dut.v_out)
        if int(dut.v_out.value) == line:
            return


async def record_lines(
    dut: "DUT", first: int, last: int, names: list[str]
) -> dict[int, dict[str, set[int]]]:
    """For each line from `first` to `last`, the dots at whose PCLK each
    signal is high."""
    await seek_line(dut, first)
    lines = range(first, last + 1)
    high = {line: {name: set() for name in names} for line in lines}
    while True:
        await RisingEdge(dut.n_pclk)
        v, h = position(dut)
        if v not in lines:
            return high
        for name in names:
            if getattr(dut, name).value == 1:
                high[v][name].add(h)


async def record_line(dut: "DUT", line: int, names: list[str]) -> dict[str, set[int]]:
    return (await record_lines(dut, line, line, names))[line]


def dots(*ranges: tuple[int, int]) -> set[int]:
    """The dots in each inclusive range."""
    return {dot for first, last in ranges for dot in range(first, last + 1)}


def video(*segments: tuple[int, int]) -> set[int]:
    """The dots of NESdev's NTSC video segments, each a start and a length,
    in the timing generator's numbering. A segment that runs past the end of
    the line wraps around to its start, as it does when it comes every line."""
    return {
        (start + VIDEO_OFFSET + i) % DOTS_PER_LINE
        for start, length in segments
        for i in range(length)
    }


class FrameTimer:
    """Times frames from the start of each VBlank (`VSET` rising)."""

    def __init__(self, dut: "DUT"):
        self.dut = dut
        self.starts: list[float] = []
        cocotb.start_soon(self._run())

    async def _run(self):
        while True:
            await RisingEdge(self.dut.vblank_set_VSET)
            self.starts.append(get_sim_time(unit="ns"))

    async def wait(self, frames: int):
        """Wait for `frames` more VBlanks."""
        for _ in range(frames):
            await RisingEdge(self.dut.vblank_set_VSET)
        await Timer(1, unit="ns")

    def lengths(self) -> list[int]:
        """The length in dots of each frame timed so far."""
        return [round((b - a) / DOT) for a, b in pairwise(self.starts)]


@cocotb.test()
async def test_line_counts_0_to_340(dut: "DUT"):
    """A line is 341 dots, numbered 0-340, and the next line starts at 0."""
    await setup(dut)
    await seek_line(dut, 5)
    seen = []
    for _ in range(DOTS_PER_LINE + 1):
        await RisingEdge(dut.n_pclk)
        seen.append(position(dut))
    assert seen == [(5, h) for h in range(DOTS_PER_LINE)] + [(6, 0)]


@cocotb.test()
async def test_frame_length_not_rendering(dut: "DUT"):
    """With rendering disabled, every frame is 341 x 262 dots."""
    await setup(dut, black=1)
    timer = FrameTimer(dut)
    await timer.wait(4)
    assert timer.lengths() == [DOTS_PER_FRAME] * 3


@cocotb.test()
async def test_odd_frames_skip_a_dot(dut: "DUT"):
    """While rendering, frames alternate between 89342 and 89341 dots: the
    short frame's pre-render line jumps from dot 339 to line 0, dot 0."""
    await setup(dut)
    timer = FrameTimer(dut)
    await timer.wait(5)
    lengths = timer.lengths()
    assert sorted(set(lengths)) == [DOTS_PER_FRAME - 1, DOTS_PER_FRAME], lengths
    assert all(a != b for a, b in pairwise(lengths)), lengths

    # The frame now starting is short if the last one wasn't
    if lengths[-1] == DOTS_PER_FRAME - 1:
        await timer.wait(1)
    await seek_line(dut, 261)
    ends = []
    while ends[-1:] != [(0, 0)]:
        await RisingEdge(dut.n_pclk)
        ends.append(position(dut))
    assert ends[-3:] == [(261, 338), (261, 339), (0, 0)]


@cocotb.test()
async def test_skip_needs_rendering_at_the_pre_render_line(dut: "DUT"):
    """Disabling rendering during the pre-render line of a short frame makes
    it long, and the frame after it is long too: the skip alternates by
    frame, whether or not the dot was skipped."""
    await setup(dut)
    timer = FrameTimer(dut)
    await timer.wait(3)
    if timer.lengths()[-1] == DOTS_PER_FRAME - 1:
        await timer.wait(1)
    # This frame would be short
    await seek_line(dut, 261)
    dut.black_BLACK.value = 1
    await seek_line(dut, 0)
    dut.black_BLACK.value = 0
    await timer.wait(3)
    assert timer.lengths()[-3:] == [DOTS_PER_FRAME, DOTS_PER_FRAME, DOTS_PER_FRAME - 1]


@cocotb.test()
async def test_vertical_signals(dut: "DUT"):
    """Line by line, at dot 1: VBlank (`VB`) from line 240 to 261, rendering
    (BLNK low) on lines 261 and 0-239, `VSET` on line 241 (where the VBlank
    flag is set) and `RESCL` on line 261 (where the flags are cleared)."""
    await setup(dut)
    await seek_line(dut, 0)
    names = ["vblank_VB", "blank_BLNK", "vblank_set_VSET", "vblank_clear_RESCL"]
    high: dict[str, set[int]] = {name: set() for name in names}
    for line in range(LINES_PER_FRAME):
        if line:
            await Edge(dut.v_out)
        await RisingEdge(dut.n_pclk)
        await RisingEdge(dut.n_pclk)
        assert position(dut) == (line, 1)
        for name in names:
            if getattr(dut, name).value == 1:
                high[name].add(line)
    assert high["vblank_VB"] == dots((240, 261))
    assert high["blank_BLNK"] == dots((240, 260))
    assert high["vblank_set_VSET"] == {241}
    assert high["vblank_clear_RESCL"] == {261}


@cocotb.test()
async def test_vblank_edges(dut: "DUT"):
    """`VSET` starts during dot 0 of line 241, so the VBlank flag can be set
    at dot 1, and `RESCL` is high from dot 1 of line 261 to dot 0 of line 0."""
    await setup(dut)
    await RisingEdge(dut.vblank_set_VSET)
    await RisingEdge(dut.n_pclk)
    assert position(dut) == (241, 1)
    await RisingEdge(dut.vblank_clear_RESCL)
    await RisingEdge(dut.n_pclk)
    assert position(dut) == (261, 1)
    await FallingEdge(dut.vblank_clear_RESCL)
    await RisingEdge(dut.n_pclk)
    assert position(dut) == (0, 1)


FETCHES = [
    "fetch_name_table_F_NT",
    "fetch_attribute_F_AT",
    "fetch_tile_a_F_TA",
    "fetch_tile_b_F_TB",
    "fetch_region_FO",
    "object_read_OBJ_READ",
    "init_oam2_I_OAM2",
    "visible_VIS",
    "start_evaluation_S_EV",
    "evaluation_EVAL",
    "end_evaluation_E_EV",
    "clear_hpos_Z_HPOS",
    "scroll_copy_SC_CNT",
]


def background_fetches(offset: int) -> set[int]:
    """The dots of the background fetch region (1-256, 321-336) that are
    `offset` and `offset + 1` into each group of 8 (counting from 1)."""
    return {dot for dot in dots((1, 256), (321, 336)) if (dot - 1) % 8 in (offset - 1, offset)}


@cocotb.test()
async def test_rendering_line(dut: "DUT"):
    """On a visible line, while rendering, each fetch signal covers the dots
    NESdev's PPU rendering page gives for it."""
    await setup(dut)
    high = await record_line(dut, 10, FETCHES)
    # Name table bytes at cycles 1-2 of every 8, including the garbage
    # fetches during the sprite fetches and the fetch at 337-338. (NESdev's
    # second fetch at 339-340 is the address multiplexer's default address:
    # F_NT isn't raised.)
    assert high["fetch_name_table_F_NT"] == {dot for dot in range(1, 341) if (dot - 1) % 8 in (0, 1)}
    # Attribute bytes at 3-4, pattern table low at 5-6 and high at 7-8, in
    # the background fetch region
    assert high["fetch_attribute_F_AT"] == background_fetches(3)
    assert high["fetch_tile_a_F_TA"] == background_fetches(5)
    assert high["fetch_tile_b_F_TB"] == background_fetches(7)
    assert high["fetch_region_FO"] == dots((1, 256), (321, 336))
    # Sprite fetches at 257-320, secondary OAM clear at 1-64, pixels output
    # at 1-256
    assert high["object_read_OBJ_READ"] == dots((257, 320))
    assert high["init_oam2_I_OAM2"] == dots((1, 64))
    assert high["visible_VIS"] == dots((1, 256))
    # Visual 2C02: hpos_eq_65, hpos_eq_63_255_or_339, hpos_eq_255 and
    # hpos_eq_339, each latched twice. Evaluation ends at 256.
    assert high["start_evaluation_S_EV"] == {66}
    assert high["evaluation_EVAL"] == {64, 256, 340}
    assert high["end_evaluation_E_EV"] == {256}
    assert high["clear_hpos_Z_HPOS"] == {340}
    # The vertical scroll copy runs during dots 280-304 (the tile counters
    # only act on it during the pre-render line)
    assert high["scroll_copy_SC_CNT"] == dots((280, 304))


@cocotb.test()
async def test_pre_render_line(dut: "DUT"):
    """The pre-render line fetches like a visible line, but outputs no
    pixels."""
    await setup(dut)
    high = await record_line(dut, 261, FETCHES)
    assert high["visible_VIS"] == set()
    assert high["fetch_region_FO"] == dots((1, 256), (321, 336))
    assert high["object_read_OBJ_READ"] == dots((257, 320))
    assert high["scroll_copy_SC_CNT"] == dots((280, 304))


@cocotb.test()
async def test_not_rendering(dut: "DUT"):
    """With rendering disabled, nothing is fetched and no pixels are drawn."""
    await setup(dut, black=1)
    high = await record_line(dut, 10, FETCHES)
    assert {name: sorted(d) for name, d in high.items() if d} == {}


@cocotb.test()
async def test_post_render_line(dut: "DUT"):
    """Line 240 is idle: nothing is fetched. `SC_CNT` comes every line while
    rendering is enabled, since it's only gated by the register."""
    await setup(dut)
    high = await record_line(dut, 240, FETCHES)
    assert {name: sorted(d) for name, d in high.items() if d} == {
        "scroll_copy_SC_CNT": sorted(dots((280, 304)))
    }


@cocotb.test()
async def test_clipping(dut: "DUT"):
    """With clipping enabled, `CLIP_O` and `CLIP_B` cover the left 8 pixels
    of the visible dots, 1-8. Disabled, they never rise."""
    await setup(dut, clip=1)
    names = ["clip_objects_CLIP_O", "clip_background_CLIP_B", "visible_VIS"]
    high = await record_line(dut, 10, names)
    for name in names[:2]:
        assert high[name] & high["visible_VIS"] == dots((1, 8)), (name, sorted(high[name]), sorted(high["visible_VIS"]))
    dut.clip_objects_OBCLIP.value = 0
    dut.clip_background_BGCLIP.value = 0
    high = await record_line(dut, 12, names)
    assert not high["clip_objects_CLIP_O"] and not high["clip_background_CLIP_B"]


VIDEO = ["sync_SYNC", "burst_BURST", "picture_PICTURE"]


def check_video_line(high: dict[str, set[int]], line: int, sync: set[int], burst: set[int], picture: set[int]):
    for name, expected in (("sync_SYNC", sync), ("burst_BURST", burst), ("picture_PICTURE", picture)):
        assert high[name] == expected, f"Line {line} {name}: {sorted(high[name] ^ expected)} differ"


#: Horizontal sync and colorburst
HSYNC = video((277, 25))
BURST = video((306, 15))
#: The picture on a visible line: the pulse at 326 and the left border (both
#: carried over from the line before), the active picture, and the right
#: border, up to the front porch at 268
PICTURE = video((326, 1), (327, 15), (1, 256), (257, 11))


@cocotb.test()
async def test_video_lines(dut: "DUT"):
    """Sync, colorburst and picture, line by line, against NESdev's NTSC video
    tables: hsync for 25 dots, 4 dots of back porch, colorburst for 15, 5 more
    of back porch, then the picture (pulse, left border, active picture,
    right border) until the front porch. The bottom border is on lines 240
    and 241, then the lines are blank until the picture starts again at the
    end of line 261."""
    await setup(dut, black=1)
    high = await record_lines(dut, 239, 243, VIDEO)
    for line in (239, 240):
        check_video_line(high[line], line, HSYNC, BURST, PICTURE)
    # Line 241's picture is the end of line 240's, up to the front porch
    check_video_line(high[241], 241, HSYNC, BURST, dots((0, 270)))
    for line in (242, 243):
        check_video_line(high[line], line, HSYNC, BURST, set())
    high = await record_lines(dut, 260, 261, VIDEO)
    check_video_line(high[260], 260, HSYNC, BURST, set())
    # The pulse and the left border of line 0 (dots 329-340)
    check_video_line(high[261], 261, HSYNC, BURST, dots((329, 340)))
    high = await record_lines(dut, 0, 1, VIDEO)
    for line in (0, 1):
        check_video_line(high[line], line, HSYNC, BURST, PICTURE)


@cocotb.test()
async def test_video_vsync(dut: "DUT"):
    """The vertical sync pulse: from the hsync of line 244, sync for 318
    dots, then a serration (blank) until the next line's hsync, three times
    over. The last serration ends with an ordinary hsync, and colorburst comes
    back.

    NESdev gives the serration's length as 32 dots, but it starts at 254 and
    the next pulse at 277, and the 318 dots of the pulse and the serration's
    make a line, so it's 23."""
    await setup(dut, black=1)
    high = await record_lines(dut, 243, 248, VIDEO)
    serration = video((254, 23))
    line = dots((0, 340))
    check_video_line(high[243], 243, HSYNC, BURST, set())
    # NESdev's pulse starts at 277 and lasts to the end of the line
    check_video_line(high[244], 244, dots((280, 340)), set(), set())
    for v in (245, 246):
        check_video_line(high[v], v, line - serration, set(), set())
    check_video_line(high[247], 247, line - serration - dots((305, 340)), BURST, set())
    check_video_line(high[248], 248, HSYNC, BURST, set())


@cocotb.test()
async def test_delayed_h(dut: "DUT"):
    """H0'-H2' are the H count latched during `/PCLK`, and H0''-H5'' the
    same latched again: during a dot's PCLK, H'' holds the dot before."""
    await setup(dut)
    await seek_line(dut, 3)
    for _ in range(80):
        await RisingEdge(dut.n_pclk)
        h = int(dut.h_out.value)
        previous = (h - 1) % DOTS_PER_LINE
        assert int(dut.h_delayed_H_DD.value) == previous % 64, h
        assert int(dut.h0_delayed_H0_D.value) == previous & 1, h
        await Timer(DOT // 2 - METACLOCK_PERIOD, unit="ns")
        assert int(dut.h0_delayed_H0_D.value) == h & 1, h
        assert int(dut.h1_delayed_H1_D.value) == (h >> 1) & 1, h
        assert int(dut.h2_delayed_H2_D.value) == (h >> 2) & 1, h
