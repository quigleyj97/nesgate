from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Timer

if TYPE_CHECKING:
    from stack_pointer import StackPointer as DUT


async def setup(dut: "DUT"):
    cocotb.start_soon(Clock(dut.metaclock, 1, unit="ns").start())
    dut.phi2.value = 0
    dut.signal_S_SB.value = 0
    dut.signal_S_ADL.value = 0
    dut.signal_SB_S.value = 0
    dut.signal_S_S.value = 0
    dut.bus_SB_in.value = 0
    dut.bus_ADL_in.value = 0
    await Timer(1, unit="ns")


async def load(dut: "DUT", value: int):
    """Load S from SB during Phi1, and pass it to the outputs during Phi2."""
    dut.bus_SB_in.value = value
    dut.signal_SB_S.value = 1
    await ClockCycles(dut.metaclock, 2)
    dut.signal_SB_S.value = 0
    await phi2(dut)


async def phi2(dut: "DUT"):
    """Run Phi2, which passes the input latch to the outputs."""
    dut.phi2.value = 1
    await ClockCycles(dut.metaclock, 2)
    dut.phi2.value = 0
    await Timer(1, unit="ns")


async def refresh(dut: "DUT"):
    """Refresh the input latch from the output latch (S/S) through Phi1, then
    run Phi2."""
    dut.signal_S_S.value = 1
    await ClockCycles(dut.metaclock, 2)
    dut.signal_S_S.value = 0
    await phi2(dut)


@cocotb.test()
async def test_stack_pointer(dut: "DUT"):
    """S loads from SB, and drives SB and ADL."""
    await setup(dut)
    await load(dut, 0b10101010)
    assert dut.register_value.value == 0b10101010, "Stack pointer did not load the correct value from bus_SB"

    # Test outputting the stack pointer value to bus_SB
    dut.signal_S_SB.value = 1
    await Timer(1, unit="ns")
    assert dut.bus_SB_out.value == 0b10101010, "Stack pointer did not output the correct value to bus_SB"
    dut.signal_S_SB.value = 0
    await Timer(1, unit="ns")
    assert dut.bus_SB_out.value == 0xFF, "bus_SB should be released (all ones) when signal_S_SB is low"

    # Test outputting the stack pointer value to bus_ADL
    dut.signal_S_ADL.value = 1
    await Timer(1, unit="ns")
    assert dut.bus_ADL_out.value == 0b10101010, "Stack pointer did not output the correct value to bus_ADL"
    dut.signal_S_ADL.value = 0
    await Timer(1, unit="ns")
    assert dut.bus_ADL_out.value == 0xFF, "bus_ADL should be released (all ones) when signal_S_ADL is low"

    # Test that the stack pointer retains its value when no signals are active
    dut.bus_SB_in.value = 0b11111111
    dut.phi2.value = 1
    await ClockCycles(dut.metaclock, 2)
    dut.phi2.value = 0
    assert dut.register_value.value == 0b10101010, "Stack pointer value changed unexpectedly"


@cocotb.test()
async def test_outputs_old_value_while_loading(dut: "DUT"):
    """A value loaded during Phi1 only reaches the outputs in Phi2, so S can
    drive its old value while it loads a new one."""
    await setup(dut)
    await load(dut, 0xFF)

    dut.signal_S_ADL.value = 1
    dut.bus_SB_in.value = 0x12
    dut.signal_SB_S.value = 1
    await ClockCycles(dut.metaclock, 3)
    assert dut.bus_ADL_out.value == 0xFF, "S/ADL changed before Phi2"
    dut.signal_SB_S.value = 0
    dut.phi2.value = 1
    await ClockCycles(dut.metaclock, 2)
    dut.phi2.value = 0
    await Timer(1, unit="ns")
    assert dut.bus_ADL_out.value == 0x12, "The new value did not reach S/ADL during Phi2"
    dut.signal_S_ADL.value = 0


@cocotb.test()
async def test_refresh_keeps_value(dut: "DUT"):
    """S/S refreshes the input latch from the output latch, so S keeps its
    value, whatever SB and ADL hold while S doesn't drive them."""
    await setup(dut)
    await load(dut, 0x5C)
    dut.bus_SB_in.value = 0x00
    dut.bus_ADL_in.value = 0x00
    await refresh(dut)
    assert dut.register_value.value == 0x5C


@cocotb.test()
async def test_refresh_through_sb(dut: "DUT"):
    """With S/SB on, the refresh takes the output latch's node as SB leaves it,
    so S picks up the wired-AND of S and the rest of SB. LAS loads S AND the
    operand into S this way, without SB/S."""
    await setup(dut)
    await load(dut, 0xF3)
    dut.signal_S_SB.value = 1
    # SB as the bus multiplexer resolves it: S wired-ANDed with the operand
    dut.bus_SB_in.value = 0xF3 & 0x5E
    await refresh(dut)
    dut.signal_S_SB.value = 0
    assert dut.register_value.value == 0x52


@cocotb.test()
async def test_refresh_through_adl(dut: "DUT"):
    """With S/ADL on, the refresh takes ADL back the same way."""
    await setup(dut)
    await load(dut, 0xFF)
    dut.signal_S_ADL.value = 1
    dut.bus_ADL_in.value = 0x7E
    await refresh(dut)
    dut.signal_S_ADL.value = 0
    assert dut.register_value.value == 0x7E
