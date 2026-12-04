from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import Timer

if TYPE_CHECKING:
    from data_input_latch import DataInputLatch as DUT


@cocotb.test()
async def test_data_input_latch(dut: "DUT"):
    """The latch follows the data pins while load (Phi2) is high, and keeps
    the last value once it falls. (The bus multiplexer joins it to the
    buses.)"""
    cocotb.start_soon(Clock(dut.metaclock, 1, unit="ns").start())
    dut.data_in.value = 0x00
    dut.load.value = 0
    await Timer(1, unit="ns")
    dut.load.value = 1
    await Timer(2, unit="ns")
    dut.data_in.value = 0x96
    await Timer(2, unit="ns")
    assert dut.data_out.value == 0x96, "The latch should follow the data pins while load is high"
    dut.load.value = 0
    await Timer(1, unit="ns")
    dut.data_in.value = 0x00
    await Timer(2, unit="ns")
    assert dut.data_out.value == 0x96, "The latch should keep its value once load falls"
