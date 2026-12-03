"""Tests for the frame timing generator (`video_timing`).

Records a whole frame, one sample per pixel, and checks it against the
frame's timing (`timing.Timing`): CEA-861's 640x480p with the default
generics, or the frame the `test` script asks for with `-g` overrides.

Horizontal timing is checked pixel by pixel. VSYNC is checked the way
CEA-861 defines it for progressive formats, in lines that start at HSYNC's
leading edge: its edges coincide with HSYNC leading edges, it lasts `v_sync`
lines, the front porch is `v_front_porch` whole lines after the one that
ends with the last visible pixel, and the back porch is `v_back_porch` whole
lines before the one that starts with the next frame's first visible pixel.
"""

from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from cores.video.timing import Timing

if TYPE_CHECKING:
    from video_timing import VideoTiming as DUT


@dataclass(frozen=True)
class Pixel:
    x: int
    y: int
    hsync: int
    vsync: int
    data_enable: int


async def record_frame(dut: "DUT", timing: Timing) -> list[Pixel]:
    """Sample the outputs once per pixel clock, for a frame and a line."""
    cocotb.start_soon(Clock(dut.pixel_clock, 10, unit="ns").start(start_high=False))
    pixels = []
    for _ in range(timing.h_total * (timing.v_total + 1)):
        await FallingEdge(dut.pixel_clock)
        pixels.append(Pixel(
            x=int(dut.x.value),
            y=int(dut.y.value),
            hsync=int(dut.hsync.value),
            vsync=int(dut.vsync.value),
            data_enable=int(dut.data_enable.value),
        ))
    return pixels


def leading_edges(levels: list[int], active: int) -> list[int]:
    """The indices where `levels` becomes `active`."""
    return [index for index in range(1, len(levels)) if levels[index] == active != levels[index - 1]]


@cocotb.test()
async def verify_frame(dut: "DUT"):
    timing = Timing.from_environment()
    pixels = await record_frame(dut, timing)
    active = timing.sync_active

    # The counters scan the frame, one pixel per clock
    for previous, pixel in pairwise(pixels):
        x = (previous.x + 1) % timing.h_total
        y = previous.y if x else (previous.y + 1) % timing.v_total
        assert (pixel.x, pixel.y) == (x, y), f"{pixel} follows {previous}"
    assert any(pixel.x == pixel.y == 0 for pixel in pixels), "No new frame"

    # (0, 0) is the top left visible pixel
    for pixel in pixels:
        visible = pixel.x < timing.h_active and pixel.y < timing.v_active
        assert pixel.data_enable == visible, pixel

    # Each line: the visible pixels, the front porch, HSYNC, the back porch
    h_sync_start = timing.h_active + timing.h_front_porch
    for pixel in pixels:
        in_sync = h_sync_start <= pixel.x < h_sync_start + timing.h_sync
        assert pixel.hsync == (active if in_sync else 1 - active), pixel

    hsync_edges = leading_edges([pixel.hsync for pixel in pixels], active)
    vsync_starts = leading_edges([pixel.vsync for pixel in pixels], active)
    vsync_ends = leading_edges([pixel.vsync for pixel in pixels], 1 - active)
    assert len(vsync_starts) == len(vsync_ends) == 1, "Expected one VSYNC pulse"
    start, end = vsync_starts[0], vsync_ends[0]
    assert pixels[start - 1].vsync != active

    assert start in hsync_edges, f"VSYNC starts at {pixels[start]}, not with HSYNC"
    assert end in hsync_edges, f"VSYNC ends at {pixels[end]}, not with HSYNC"
    assert end - start == timing.v_sync * timing.h_total

    # The HSYNC leading edges after the last visible pixel: the first ends
    # its line, then come the front porch lines
    last_visible = max(index for index in range(start) if pixels[index].data_enable)
    front_porch = [edge for edge in hsync_edges if last_visible < edge <= start]
    assert len(front_porch) == timing.v_front_porch + 1

    # The HSYNC leading edges from the end of VSYNC to the next frame: the
    # back porch lines, then the line that starts with the first visible
    # pixel, after HSYNC and the horizontal back porch
    first_visible = min(index for index in range(end, len(pixels)) if pixels[index].data_enable)
    back_porch = [edge for edge in hsync_edges if end <= edge < first_visible]
    assert len(back_porch) == timing.v_back_porch + 1
    assert first_visible - back_porch[-1] == timing.h_sync + timing.h_back_porch
    assert (pixels[first_visible].x, pixels[first_visible].y) == (0, 0)
