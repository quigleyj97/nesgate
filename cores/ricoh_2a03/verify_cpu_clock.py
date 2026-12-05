"""Tests for the CPU clock (`cpu_clock`).

NESdev documents the NTSC 2A03's clocks: the CPU runs at the master clock
(`CLK`, 21.477 MHz) divided by 12, and the `M2` pin is high for 15 of every
24 `CLK` half-cycles (the 2A03G's duty cycle, which Visual 2A03 is), falling
as each CPU cycle starts. Phi2 is high for half the cycle, at its end, when
the CPU reads. During reset every pin but the audio ones floats.

Two things come from the die instead: M2 doesn't float while DBG is high, and
the divider finds its way into step from any state it powers up in.

`CLK` is driven at its fastest here, one metaclock cycle per half-cycle, and
each test samples the outputs at the end of each half-cycle.
"""

from itertools import pairwise
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.handle import Force, Release
from cocotb.triggers import FallingEdge, Timer

if TYPE_CHECKING:
    from cpu_clock import CpuClock as DUT

#: The metaclock's period, in ns: also each `CLK` half-cycle's
METACLOCK_PERIOD = 2
#: `CLK` half-cycles in a CPU cycle
HALVES_PER_CYCLE = 24
#: `CLK` half-cycles M2 is high for in each CPU cycle
M2_HIGH_HALVES = 15


class Sample:
    def __init__(self, dut: "DUT"):
        self.clk = int(dut.clock_CLK.value)
        self.phi1 = int(dut.phi1.value)
        self.phi2 = int(dut.phi2.value)
        self.m2 = int(dut.clock_M2.value)
        self.m2_driven = int(dut.output_enable_M2.value)


async def setup(dut: "DUT"):
    dut.clock_CLK.value = 0
    dut.reset_RES.value = 0
    dut.debug_DBG.value = 0
    cocotb.start_soon(Clock(dut.metaclock, METACLOCK_PERIOD, unit="ns").start())
    # CLK changes on the falling edge, away from the sampling edge
    await FallingEdge(dut.metaclock)


async def halves(dut: "DUT", count: int) -> list[Sample]:
    """Run `count` `CLK` half-cycles, and sample the outputs at the end of
    each."""
    samples = []
    for _ in range(count):
        dut.clock_CLK.value = 1 - int(dut.clock_CLK.value)
        await Timer(METACLOCK_PERIOD, unit="ns")
        samples.append(Sample(dut))
    return samples


def runs(levels: list[int]) -> list[tuple[int, int]]:
    """Each run of equal levels, and its length."""
    result: list[list[int]] = []
    for level in levels:
        if result and result[-1][0] == level:
            result[-1][1] += 1
        else:
            result.append([level, 1])
    return [(level, length) for level, length in result]


def falls(levels: list[int]) -> list[int]:
    """The indices at which `levels` goes from 1 to 0."""
    return [i + 1 for i, (a, b) in enumerate(pairwise(levels)) if a == 1 and b == 0]


def check_cycles(samples: list[Sample], where: str = ""):
    """Check every whole CPU cycle in `samples`, from the first fall of M2:
    Phi2 is high for the last 12 half-cycles, M2 for the last 15, Phi1 is
    Phi2's complement, and each cycle starts as `CLK` falls."""
    start = falls([s.m2 for s in samples])[0]
    whole = (len(samples) - start) // HALVES_PER_CYCLE
    assert whole >= 2, f"{where}Too few cycles to check"
    for cycle in range(whole):
        first = start + cycle * HALVES_PER_CYCLE
        window = samples[first : first + HALVES_PER_CYCLE]
        at = f"{where}CPU cycle {cycle} (CLK half-cycle {first})"
        assert window[0].clk == 0, f"{at}: started as CLK rose"
        assert [s.phi2 for s in window] == [0] * 12 + [1] * 12, f"{at}: Phi2 is {[s.phi2 for s in window]}"
        assert all(s.phi1 == 1 - s.phi2 for s in window), f"{at}: Phi1 isn't Phi2's complement"
        expected_m2 = [0] * (HALVES_PER_CYCLE - M2_HIGH_HALVES) + [1] * M2_HIGH_HALVES
        assert [s.m2 for s in window] == expected_m2, f"{at}: M2 is {[s.m2 for s in window]}"


@cocotb.test()
async def test_divides_by_twelve(dut: "DUT"):
    """Phi2's period is 12 `CLK` cycles, high for 6 and low for 6, and Phi1 is
    its complement. Each phase starts as `CLK` falls."""
    await setup(dut)
    samples = await halves(dut, 10 * HALVES_PER_CYCLE)
    phi2 = [s.phi2 for s in samples]
    lengths = {length for _, length in runs(phi2)[1:-1]}
    assert lengths == {12}, f"Phi2's phases last {lengths} CLK half-cycles"
    changes = [i + 1 for i, (a, b) in enumerate(pairwise(phi2)) if a != b]
    assert all(samples[i].clk == 0 for i in changes), "Phi2 changed as CLK rose"
    assert all(s.phi1 == 1 - s.phi2 for s in samples), "Phi1 isn't Phi2's complement"


@cocotb.test()
async def test_m2(dut: "DUT"):
    """M2 is high for 15 of every 24 `CLK` half-cycles: from 3 before Phi2
    rises, as `CLK` rises, until Phi2 falls, which starts the next cycle."""
    await setup(dut)
    samples = await halves(dut, 10 * HALVES_PER_CYCLE)
    check_cycles(samples)
    rises = [i + 1 for i, (a, b) in enumerate(pairwise([s.m2 for s in samples])) if a == 0 and b == 1]
    assert all(samples[i].clk == 1 for i in rises), "M2 rose as CLK fell"
    assert all(s.m2_driven for s in samples), "M2 floated out of reset"


@cocotb.test()
async def test_m2_floats_during_reset(dut: "DUT"):
    """M2 floats while /RES is held, and the divider keeps running."""
    await setup(dut)
    await halves(dut, 37)
    dut.reset_RES.value = 1
    samples = await halves(dut, 6 * HALVES_PER_CYCLE)
    assert not any(s.m2_driven for s in samples), "M2 was driven during reset"
    check_cycles(samples, "During reset: ")
    dut.reset_RES.value = 0
    samples = await halves(dut, 1)
    assert samples[0].m2_driven, "M2 still floats after reset"


@cocotb.test()
async def test_m2_runs_during_reset_in_test_mode(dut: "DUT"):
    """With DBG high, M2 is driven during reset too."""
    await setup(dut)
    dut.debug_DBG.value = 1
    dut.reset_RES.value = 1
    samples = await halves(dut, 6 * HALVES_PER_CYCLE)
    assert all(s.m2_driven for s in samples), "M2 floated during reset with DBG high"
    check_cycles(samples)
    dut.reset_RES.value = 0
    dut.debug_DBG.value = 0


@cocotb.test()
async def test_finds_its_step(dut: "DUT"):
    """Whatever state the divider powers up in, it's dividing by 12 within
    five `CLK` cycles.

    Each stage's output latch takes its input latch's value inverted, so
    after the first `CLK` cycle, the state is set by the six outputs alone.
    So this sets them to each of their 64 values for a `CLK` high half-cycle,
    while the input latches take them in, and checks the cycles that follow.
    (GHDL keeps a deposit in a signal a process drives until the process's
    value changes, so the outputs are forced, then released as `CLK` falls,
    when the process loads them again.)"""
    await setup(dut)
    for state in range(64):
        while int(dut.clock_CLK.value) == 1:
            await halves(dut, 1)
        dut.clock_CLK.value = 1
        dut.low_latches.value = Force(state)
        await Timer(METACLOCK_PERIOD, unit="ns")
        assert int(dut.low_latches.value) == state, "The outputs didn't take the state"
        dut.low_latches.value = Release()
        await halves(dut, 10)
        samples = await halves(dut, 4 * HALVES_PER_CYCLE)
        check_cycles(samples, f"From {state:06b}: ")
