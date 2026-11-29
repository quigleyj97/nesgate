"""Tests for the VBlank flag and interrupt (`vblank_interrupt`), against
NESdev's PPU registers and NMI pages.

The flag is set at dot 1 of line 241 and cleared at dot 1 of the pre-render
line, and by reading `$PPUSTATUS`. `/INT` is low while the flag and `$PPUCTRL` bit 7
are both set. Reading `$PPUSTATUS` just as the flag is set reads it clear and
suppresses it, and the interrupt, for the frame.

The testbench plays the timing generator: `VSET` rises during the `/PCLK` of
dot 0 of line 241 and lasts the line, and `RESCL` likewise on line 261.
"""

from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from vblank_interrupt import VblankInterrupt as DUT


async def setup(dut: "DUT", enable: int = 1) -> PixelClock:
    clock = PixelClock(dut)
    dut.vblank_set_VSET.value = 0
    dut.vblank_clear_RESCL.value = 1
    dut.enable_nmi_VBL.value = enable
    dut.read_R2.value = 0
    await clock.start()
    await clock.run(2)
    dut.vblank_clear_RESCL.value = 0
    await clock.run(2)
    return clock


async def start_vblank(dut: "DUT", clock: PixelClock):
    """Run dot 0 of line 241: `VSET` rises during its `/PCLK`."""
    await clock.dot(n_pclk={"vblank_set_VSET": 1})
    dut.vblank_set_VSET.value = 1


async def read_2002(dut: "DUT", clock: PixelClock, dots: int = 2) -> int:
    """Read `$PPUSTATUS` for `dots` dots, as a CPU read lasting about 1.5 dots
    does, starting at a PCLK. Returns bit 7."""
    dut.read_R2.value = 1
    await clock.run(dots)
    value = int(dut.bus_DB_out.value)
    dut.read_R2.value = 0
    assert value & 0x7F == 0x7F, "Drove bits 0-6"
    return value >> 7


@cocotb.test()
async def test_set_at_dot_1(dut: "DUT"):
    """The flag, and the interrupt, rise at dot 1 of line 241."""
    clock = await setup(dut)
    interrupt: list[tuple[str, int]] = []
    clock.monitors.append(
        lambda phase, dot: interrupt.append((phase, dot)) if dut.interrupt_INT.value else None
    )
    await clock.run(3)
    start = clock.dots
    await start_vblank(dut, clock)
    await clock.run(4)
    assert interrupt[0] == ("pclk", start + 1), interrupt[:2]
    assert len(interrupt) == 8, "Didn't stay set"


@cocotb.test()
async def test_read_clears(dut: "DUT"):
    """Reading `$PPUSTATUS` returns the flag in bit 7 and clears it: the
    interrupt ends, and the next read returns 0."""
    clock = await setup(dut)
    await start_vblank(dut, clock)
    await clock.run(20)
    assert dut.interrupt_INT.value == 1
    assert await read_2002(dut, clock) == 1
    assert dut.interrupt_INT.value == 0, "The read didn't clear the interrupt"
    await clock.run(20)
    assert await read_2002(dut, clock) == 0
    assert dut.interrupt_INT.value == 0


@cocotb.test()
async def test_released_when_not_read(dut: "DUT"):
    """The flag is only driven onto the bus during a read."""
    clock = await setup(dut)
    await start_vblank(dut, clock)
    await clock.run(5)
    assert dut.bus_DB_out.value == 0xFF
    dut.vblank_set_VSET.value = 0
    await read_2002(dut, clock)
    await clock.dot()
    dut.read_R2.value = 1
    await clock.dot()
    assert dut.bus_DB_out.value == 0x7F, "Didn't drive a clear flag"
    dut.read_R2.value = 0
    await clock.dot()
    assert dut.bus_DB_out.value == 0xFF


@cocotb.test()
async def test_pre_render_clears(dut: "DUT"):
    """The flag is cleared at the pre-render line."""
    clock = await setup(dut)
    await start_vblank(dut, clock)
    await clock.run(10)
    dut.vblank_set_VSET.value = 0
    await clock.run(10)
    assert dut.interrupt_INT.value == 1
    await clock.dot(pclk={"vblank_clear_RESCL": 1}, n_pclk={"vblank_clear_RESCL": 1})
    assert dut.interrupt_INT.value == 0
    assert await read_2002(dut, clock) == 0


@cocotb.test()
async def test_enable(dut: "DUT"):
    """With `$PPUCTRL` bit 7 clear the flag still sets, but there's no
    interrupt. Setting the bit during VBlank raises it at once."""
    clock = await setup(dut, enable=0)
    await start_vblank(dut, clock)
    await clock.run(10)
    assert dut.interrupt_INT.value == 0
    dut.enable_nmi_VBL.value = 1
    await clock.dot()
    assert dut.interrupt_INT.value == 1
    dut.enable_nmi_VBL.value = 0
    await clock.dot()
    assert dut.interrupt_INT.value == 0
    assert await read_2002(dut, clock) == 1, "The flag wasn't set"


@cocotb.test()
async def test_read_just_before_suppresses(dut: "DUT"):
    """A read that starts during dot 0 of line 241, just before the flag is
    set, reads it clear and keeps it clear: no interrupt that frame."""
    clock = await setup(dut)
    dut.read_R2.value = 1
    await start_vblank(dut, clock)
    value = int(dut.bus_DB_out.value) >> 7
    await clock.dot()
    dut.read_R2.value = 0
    assert value == 0
    for _ in range(20):
        await clock.dot()
        assert dut.interrupt_INT.value == 0, "The flag was set anyway"
    assert await read_2002(dut, clock) == 0


@cocotb.test()
async def test_read_after_reads_set(dut: "DUT"):
    """A read two dots after the flag is set reads it set, and clears it."""
    clock = await setup(dut)
    await start_vblank(dut, clock)
    await clock.run(2)
    assert await read_2002(dut, clock) == 1
    assert dut.interrupt_INT.value == 0
