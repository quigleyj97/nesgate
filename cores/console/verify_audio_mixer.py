"""Tests for the audio mixer (`audio_mixer`), against NESdev's APU Mixer page:
its lookup tables for the 2A03's DACs, and the NES's output filters (a
first-order high-pass filter at 90 Hz, another at 440 Hz, and a first-order
low-pass filter at 14 kHz).

The filters are checked by their step response, against the exact
response of those three ideal analog filters in a row, in closed form. The
mixer's are digital and their cutoffs within 2% of those, so the test allows
2% of the step. The mixer has no reset, so the step tests run first, while
its filters are still at rest, and each step starts from where the last one
has settled. The mixing tests run the metaclock, which registers the mixed
level, but hold `CLK` still, so they leave the filters alone.
"""

import math
import random
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer
from cocotb.utils import get_sim_time

if TYPE_CHECKING:
    from audio_mixer import AudioMixer as DUT

#: The NTSC NES's master clock, in Hz
CLK_FREQUENCY = 236.25e6 / 11
CLK_PERIOD_PS = round(1e12 / CLK_FREQUENCY)

#: The level with every channel at its maximum
FULL_SCALE = 32767


def pulse_level(sum_of_squares: int) -> int:
    """NESdev's square table, scaled to the level"""
    if sum_of_squares == 0:
        return 0
    return math.floor(FULL_SCALE * 95.52 / (8128 / sum_of_squares + 100) + 0.5)


def tnd_level(index: int) -> int:
    """NESdev's triangle, noise and DMC table, by 3 TRI + 2 RND + DMC"""
    if index == 0:
        return 0
    return math.floor(FULL_SCALE * 163.67 / (24329 / index + 100) + 0.5)


def ideal_step(seconds: float) -> float:
    """The step response of a 90 Hz high-pass, a 440 Hz high-pass and a 14
    kHz low-pass filter in a row: the inverse Laplace transform of
    `H(s) / s`, with `H(s) = s / (s + a1) * s / (s + a2) * b / (s + b)`, by
    partial fractions over the poles `-a1`, `-a2` and `-b`"""
    if seconds < 0:
        return 0.0
    poles = [2 * math.pi * cutoff for cutoff in (90.0, 440.0, 14_000.0)]
    b = poles[2]
    response = 0.0
    for index, pole in enumerate(poles):
        denominator = math.prod(other - pole for other_index, other in enumerate(poles) if other_index != index)
        response += -pole * b / denominator * math.exp(-pole * seconds)
    return response


def set_channels(dut: "DUT", sqa: int = 0, sqb: int = 0, tri: int = 0, rnd: int = 0, dmc: int = 0):
    dut.output_SQA.value = sqa
    dut.output_SQB.value = sqb
    dut.output_TRI.value = tri
    dut.output_RND.value = rnd
    dut.output_DMC.value = dmc


def to_signed(value: int) -> int:
    return value - (1 << 16) if value & 0x8000 else value


async def check_step(dut: "DUT", metaclocks_per_half: int, start_dmc: int, end_dmc: int):
    """Step the DMC from `start_dmc` to `end_dmc`, with `metaclocks_per_half`
    metaclocks per CLK half-cycle, and check the output for 12 ms."""
    metaclock_period = CLK_PERIOD_PS // (2 * metaclocks_per_half)
    clk_period = 2 * metaclocks_per_half * metaclock_period
    set_channels(dut, dmc=start_dmc)
    cocotb.start_soon(Clock(dut.metaclock, metaclock_period, unit="ps").start(start_high=False))
    # CLK changes a quarter metaclock after the metaclock falls, well away
    # from its rising edge, as a register clocked by it would
    await Timer(metaclock_period // 2 + metaclock_period // 4, unit="ps")
    cocotb.start_soon(Clock(dut.clock_CLK, clk_period, unit="ps").start(start_high=False))
    await Timer(10 * clk_period, unit="ps")

    step = tnd_level(end_dmc) - tnd_level(start_dmc)
    before = to_signed(int(dut.audio_level.value))
    start = get_sim_time("ps")
    set_channels(dut, dmc=end_dmc)
    # The output may be a few CLK cycles behind
    latency = 4 * clk_period * 1e-12
    tolerance = 0.02 * abs(step) + 2
    worst = 0.0
    for _ in range(600):
        await Timer(20, unit="us")
        seconds = (get_sim_time("ps") - start) * 1e-12
        level = to_signed(int(dut.audio_level.value)) - before
        bounds = sorted((step * ideal_step(seconds), step * ideal_step(seconds - latency)))
        error = max(bounds[0] - level, level - bounds[1], 0)
        worst = max(worst, error)
        assert error <= tolerance, f"{level} at {seconds * 1e3:.3f} ms, expected {bounds[0]:.0f} to {bounds[1]:.0f}"
    dut._log.info(f"Step of {step}: off by at most {worst:.0f} beyond the latency")
    # After 12 ms, the high-pass filters have nearly taken the step away
    assert abs(to_signed(int(dut.audio_level.value)) - before) < 0.005 * abs(step)


@cocotb.test()
async def verify_step_up(dut: "DUT"):
    """The DMC steps from 0 to 127, with one metaclock per CLK half-cycle,
    as on the ULX3S."""
    await check_step(dut, 1, 0, 127)


@cocotb.test()
async def verify_step_down(dut: "DUT"):
    """The DMC steps from 127 to 32, with three metaclocks per CLK
    half-cycle: the filters update once a CLK cycle, however many metaclocks
    that is."""
    await check_step(dut, 3, 127, 32)


async def check_mix(dut: "DUT", **channels: int):
    set_channels(dut, **channels)
    await RisingEdge(dut.metaclock)
    await RisingEdge(dut.metaclock)
    squares = channels.get("sqa", 0) + channels.get("sqb", 0)
    tnd = 3 * channels.get("tri", 0) + 2 * channels.get("rnd", 0) + channels.get("dmc", 0)
    expected = pulse_level(squares) + tnd_level(tnd)
    assert int(dut.mix.value) == expected, f"{channels}: mixed to {int(dut.mix.value)}, expected {expected}"


def start_metaclock(dut: "DUT"):
    cocotb.start_soon(Clock(dut.metaclock, 10, unit="ns").start(start_high=False))


@cocotb.test()
async def verify_squares(dut: "DUT"):
    """Every pair of square levels"""
    start_metaclock(dut)
    for sqa in range(16):
        for sqb in range(16):
            await check_mix(dut, sqa=sqa, sqb=sqb)


@cocotb.test()
async def verify_triangle_noise_and_dmc(dut: "DUT"):
    """Every pair of triangle and noise levels, and every DMC level"""
    start_metaclock(dut)
    for tri in range(16):
        for rnd in range(16):
            await check_mix(dut, tri=tri, rnd=rnd)
    for dmc in range(128):
        await check_mix(dut, dmc=dmc)


@cocotb.test()
async def verify_all_channels(dut: "DUT"):
    """Random levels on every channel, and every channel at its maximum"""
    start_metaclock(dut)
    rng = random.Random(0)
    for _ in range(2000):
        await check_mix(dut, sqa=rng.randrange(16), sqb=rng.randrange(16), tri=rng.randrange(16),
                        rnd=rng.randrange(16), dmc=rng.randrange(128))
    await check_mix(dut, sqa=15, sqb=15, tri=15, rnd=15, dmc=127)
    assert int(dut.mix.value) <= FULL_SCALE
