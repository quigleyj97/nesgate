"""Tests for the H/V counter (`hv_counter`).

The counter steps once a dot while its carry in is high, its new value showing
from the dot's PCLK phase. It never wraps by itself: `clear` zeroes it on the
next PCLK, and reset zeroes it at once.

The count for the next dot is latched during each `/PCLK`, so a change to the
carry in or to reset during one dot only shows two dots later: the first dot
after reset reads 1.
"""

from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from hv_counter import HvCounter as DUT


async def setup(dut: "DUT") -> PixelClock:
    clock = PixelClock(dut)
    dut.reset_RES.value = 1
    dut.clear.value = 0
    dut.carry_in.value = 1
    await clock.start()
    await clock.run(2)
    dut.reset_RES.value = 0
    return clock


@cocotb.test()
async def test_counts_dots(dut: "DUT"):
    """Out of reset, the counter counts one a dot from 1, its value changing at
    the start of each dot and holding through it."""
    clock = await setup(dut)
    seen: list[tuple[str, int]] = []
    clock.monitors.append(lambda phase, _: seen.append((phase, int(dut.value_out.value))))
    await clock.run(341)
    for dot in range(341):
        count = dot + 1
        assert seen[2 * dot] == ("pclk", count), f"Dot {dot} read {seen[2 * dot]} in PCLK"
        assert seen[2 * dot + 1] == ("n_pclk", count), f"Dot {dot} read {seen[2 * dot + 1]}"


@cocotb.test()
async def test_carry_in(dut: "DUT"):
    """With its carry in low, the counter holds, once the count it latched
    before is out."""
    clock = await setup(dut)
    await clock.run(5)
    assert dut.value_out.value == 5
    dut.carry_in.value = 0
    await clock.run(10)
    assert dut.value_out.value == 6, "Counted without a carry in"
    dut.carry_in.value = 1
    await clock.run(3)
    assert dut.value_out.value == 8, "Didn't carry on counting"


@cocotb.test()
async def test_counts_to_511_and_wraps(dut: "DUT"):
    """All nine bits count: 511 rolls over to 0."""
    clock = await setup(dut)
    await clock.run(511)
    assert dut.value_out.value == 511
    await clock.dot()
    assert dut.value_out.value == 0


@cocotb.test()
async def test_clear(dut: "DUT"):
    """A clear during a dot's `/PCLK` zeroes the counter on the next dot, which
    then counts on from 0."""
    clock = await setup(dut)
    await clock.run(100)
    await clock.dot(n_pclk={"clear": 1})
    # The clear is sampled by the output latch during the next PCLK
    await clock.dot(pclk={"clear": 1})
    assert dut.value_out.value == 0, "Didn't clear"
    await clock.dot()
    assert dut.value_out.value == 1, "Didn't count on from 0"


@cocotb.test()
async def test_reset(dut: "DUT"):
    """Reset zeroes the counter at once, and holds it there."""
    clock = await setup(dut)
    await clock.run(50)
    dut.reset_RES.value = 1
    await clock.run(5)
    assert dut.value_out.value == 0
    dut.reset_RES.value = 0
    await clock.dot()
    assert dut.value_out.value == 1, "Didn't count on from 0 after reset"
