"""Tests for the pixel clock (`pixel_clock`).

PCLK is the master clock divided by four: 21.477 MHz in, 5.369 MHz out on an
NTSC console, with PCLK and `/PCLK` each lasting two master clock cycles.
Reset stops it.

`CLK` is driven here at its fastest, one metaclock cycle per half-cycle.
"""

from itertools import pairwise
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

if TYPE_CHECKING:
    from pixel_clock import PixelClock as DUT

#: The metaclock's period, in ns
METACLOCK_PERIOD = 2
#: The master clock's period, in ns
CLK_PERIOD = 2 * METACLOCK_PERIOD


async def setup(dut: "DUT"):
    dut.reset_RES.value = 1
    dut.clock_CLK.value = 0
    cocotb.start_soon(Clock(dut.metaclock, METACLOCK_PERIOD, unit="ns").start())
    await FallingEdge(dut.metaclock)
    cocotb.start_soon(Clock(dut.clock_CLK, CLK_PERIOD, unit="ns").start(start_high=False))
    await Timer(10 * CLK_PERIOD, unit="ns")
    dut.reset_RES.value = 0


async def edge_times(signal, count: int) -> list[float]:
    times = []
    for _ in range(count):
        await RisingEdge(signal)
        times.append(get_sim_time(unit="ns"))
    return times


@cocotb.test()
async def test_divides_by_four(dut: "DUT"):
    """PCLK's period is four `CLK` cycles, high for two."""
    await setup(dut)
    await RisingEdge(dut.pclk)
    rises = await edge_times(dut.pclk, 20)
    periods = {b - a for a, b in pairwise(rises)}
    assert periods == {4 * CLK_PERIOD}, periods
    await RisingEdge(dut.pclk)
    rise = get_sim_time(unit="ns")
    await FallingEdge(dut.pclk)
    assert get_sim_time(unit="ns") - rise == 2 * CLK_PERIOD


@cocotb.test()
async def test_phases_are_complementary(dut: "DUT"):
    """`/PCLK` is always PCLK's complement."""
    await setup(dut)
    for _ in range(200):
        await RisingEdge(dut.metaclock)
        assert dut.n_pclk.value == (1 - int(dut.pclk.value))


@cocotb.test()
async def test_reset_stops_it(dut: "DUT"):
    """During reset, PCLK stays low (so `/PCLK` stays high). Once reset is
    released it runs again within a period."""
    await setup(dut)
    await Timer(37 * CLK_PERIOD, unit="ns")
    dut.reset_RES.value = 1
    await Timer(4 * CLK_PERIOD, unit="ns")
    for _ in range(40):
        await RisingEdge(dut.metaclock)
        assert dut.pclk.value == 0, "PCLK ran during reset"
        assert dut.n_pclk.value == 1
    dut.reset_RES.value = 0
    start = get_sim_time(unit="ns")
    await RisingEdge(dut.pclk)
    assert get_sim_time(unit="ns") - start <= 4 * CLK_PERIOD
    rises = await edge_times(dut.pclk, 4)
    assert {b - a for a, b in pairwise(rises)} == {4 * CLK_PERIOD}
