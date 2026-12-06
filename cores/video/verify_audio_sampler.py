"""Tests for the audio sampler (`audio_sampler`).

The `test` script builds it with the ULX3S target's rates (25 MHz and 48
kHz: 520 5/6 pixel clocks a sample) and with a small ratio (62 1/2). The
tests check what it's for:

- Samples come at the sample rate: each `pixel_clock_frequency /
  audio_sample_rate` pixel clocks apart, rounded down or up, and exactly
  that on average.
- A steady level comes through exactly, from an audio clock faster or
  slower than the pixel clock.
- Each sample is the average of the level over its window (a power of two
  pixel clocks, starting where the sample before it was due), give or take
  how far behind the pixel clock domain's copy of the level is. The level is
  a ramp, so a sampler that picked one value instead of averaging would
  miss.
"""

import bisect
import itertools
import math
import os
from fractions import Fraction
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge
from cocotb.utils import get_sim_time

if TYPE_CHECKING:
    from audio_sampler import AudioSampler as DUT

PIXEL_PERIOD = 10_000
#: Audio clock periods to try, in ps: faster and slower than the pixel clock
AUDIO_PERIODS = (7_000, 23_000)


def ratio() -> Fraction:
    """Pixel clocks per sample, from the generics the DUT was built with"""
    frequency = int(os.environ.get("GENERIC_pixel_clock_frequency", "25000000"))
    rate = int(os.environ.get("GENERIC_audio_sample_rate", "48000"))
    return Fraction(frequency, rate)


def window() -> int:
    """The averaging window: the largest power of two that fits between two
    samples"""
    return 1 << int(math.log2(math.floor(ratio())))


def to_signed(value: int) -> int:
    return value - (1 << 16) if value & 0x8000 else value


class Recorder:
    """Records every pixel clock edge's time, and each sample the DUT makes:
    the edge that registered it, and its value."""

    def __init__(self, dut: "DUT"):
        self.edges: list[int] = []
        self.samples: list[tuple[int, int, int]] = []
        cocotb.start_soon(self._run(dut))

    async def _run(self, dut: "DUT"):
        while True:
            await RisingEdge(dut.pixel_clock)
            self.edges.append(int(get_sim_time("ps")))
            await FallingEdge(dut.pixel_clock)
            if dut.sample_valid.value == 1:
                self.samples.append((len(self.edges) - 1, to_signed(int(dut.sample_left.value)),
                                     to_signed(int(dut.sample_right.value))))

    async def wait_samples(self, dut: "DUT", count: int):
        target = len(self.samples) + count
        while len(self.samples) < target:
            await FallingEdge(dut.pixel_clock)


def start(dut: "DUT", audio_period: int) -> Recorder:
    dut.audio_left.value = 0
    dut.audio_right.value = 0
    cocotb.start_soon(Clock(dut.pixel_clock, PIXEL_PERIOD, unit="ps").start(start_high=False))
    cocotb.start_soon(Clock(dut.audio_clock, audio_period, unit="ps").start(start_high=False))
    return Recorder(dut)


@cocotb.test()
async def verify_sample_rate(dut: "DUT"):
    """Samples are the ratio apart, rounded down or up, and exactly the
    ratio on average: `denominator` samples take `numerator` pixel clocks."""
    recorder = start(dut, AUDIO_PERIODS[0])
    spacing = ratio()
    await recorder.wait_samples(dut, 4 * spacing.denominator + 1)
    edges = [edge for edge, _, _ in recorder.samples]
    gaps = [later - earlier for earlier, later in itertools.pairwise(edges)]
    assert set(gaps) <= {math.floor(spacing), math.ceil(spacing)}, f"Samples {set(gaps)} pixel clocks apart"
    for start_index in range(0, len(edges) - spacing.denominator, spacing.denominator):
        assert edges[start_index + spacing.denominator] - edges[start_index] == spacing.numerator


async def check_steady(dut: "DUT", audio_period: int):
    recorder = start(dut, audio_period)
    for left, right in ((1234, -1234), (-32768, 32767), (0, -1), (-200, 7)):
        dut.audio_left.value = left & 0xFFFF
        dut.audio_right.value = right & 0xFFFF
        # The first sample after a change may mix the old and new levels
        await recorder.wait_samples(dut, 2)
        first = len(recorder.samples)
        await recorder.wait_samples(dut, 3)
        for _, sampled_left, sampled_right in recorder.samples[first:]:
            assert (sampled_left, sampled_right) == (left, right)


@cocotb.test()
async def verify_steady_level_fast_audio_clock(dut: "DUT"):
    await check_steady(dut, AUDIO_PERIODS[0])


@cocotb.test()
async def verify_steady_level_slow_audio_clock(dut: "DUT"):
    await check_steady(dut, AUDIO_PERIODS[1])


async def check_average(dut: "DUT", audio_period: int):
    """The left channel ramps up and the right down, a step each audio clock.
    Each sample sums `window()` copies of the level, one per pixel clock edge,
    from the edge where the sample before it was due. Each copy is the level
    the audio clock domain took on some audio clock edge before, no more than
    a few cycles of each clock back (the handshake's round trip), so the
    sample lies between the averages of the ramp's values that far back and
    at each edge."""
    recorder = start(dut, audio_period)
    samples = 12
    steps = samples * ratio() * PIXEL_PERIOD / audio_period
    slope = max(1, int(60_000 / steps))
    changes: list[tuple[int, int, int]] = []

    async def ramp():
        step = 0
        while True:
            await FallingEdge(dut.audio_clock)
            left = -30_000 + slope * step
            right = 30_000 - slope * step
            dut.audio_left.value = left & 0xFFFF
            dut.audio_right.value = right & 0xFFFF
            changes.append((int(get_sim_time("ps")), left, right))
            step += 1

    cocotb.start_soon(ramp())
    await recorder.wait_samples(dut, samples)

    def level_at(time: int) -> tuple[int, int]:
        index = bisect.bisect_right(changes, (time, math.inf, math.inf)) - 1
        if index < 0:
            return 0, 0
        return changes[index][1], changes[index][2]

    # The handshake's round trip, with a cycle of each clock to spare
    lag = 4 * (PIXEL_PERIOD + audio_period)
    size = window()
    checked = 0
    for (previous, _, _), (_, left, right) in itertools.pairwise(recorder.samples):
        window_edges = recorder.edges[previous:previous + size]
        if window_edges[0] - lag < changes[0][0]:
            continue
        newest = [level_at(time) for time in window_edges]
        oldest = [level_at(time - lag) for time in window_edges]
        for channel, value in ((0, left), (1, right)):
            bounds = (sum(level[channel] for level in oldest) // size, sum(level[channel] for level in newest) // size)
            assert min(bounds) <= value <= max(bounds), f"Channel {channel}: {value} outside {bounds}"
        checked += 1
    assert checked >= samples - 3


@cocotb.test()
async def verify_average_fast_audio_clock(dut: "DUT"):
    await check_average(dut, AUDIO_PERIODS[0])


@cocotb.test()
async def verify_average_slow_audio_clock(dut: "DUT"):
    await check_average(dut, AUDIO_PERIODS[1])
