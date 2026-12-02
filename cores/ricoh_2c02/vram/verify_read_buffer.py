"""Tests for the `$PPUDATA` read buffer (`read_buffer`).

The buffer takes the VRAM bus during PD/RB, keeps it until the next one, and
drives the CPU's data bus only while XRB is low. Reset clears it (NESdev, PPU
power up state: the `PPUDATA` read buffer is `$00` after power and reset).
"""

from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

if TYPE_CHECKING:
    from read_buffer import ReadBuffer as DUT


async def setup(dut: "DUT"):
    dut.register_clear_RC.value = 0
    dut.data_to_read_buffer_PD_RB.value = 0
    dut.disconnect_read_buffer_XRB.value = 1
    dut.bus_PD_in.value = 0
    cocotb.start_soon(Clock(dut.metaclock, 2, unit="ns").start())
    await FallingEdge(dut.metaclock)


async def fill(dut: "DUT", value: int):
    dut.bus_PD_in.value = value
    dut.data_to_read_buffer_PD_RB.value = 1
    await Timer(8, unit="ns")
    dut.data_to_read_buffer_PD_RB.value = 0
    await Timer(2, unit="ns")
    dut.bus_PD_in.value = value ^ 0xFF
    await Timer(8, unit="ns")


async def read(dut: "DUT") -> int:
    dut.disconnect_read_buffer_XRB.value = 0
    await Timer(2, unit="ns")
    value = int(dut.bus_DB_out.value)
    dut.disconnect_read_buffer_XRB.value = 1
    await Timer(2, unit="ns")
    return value


@cocotb.test()
async def test_holds_last_fill(dut: "DUT"):
    """The buffer reads back the last byte PD/RB took, however often it's
    read, and releases the bus (all ones) otherwise."""
    await setup(dut)
    for value in (0x00, 0x5A, 0xA5, 0x3C):
        await fill(dut, value)
        assert await read(dut) == value
        assert await read(dut) == value, "A read changed the buffer"
        assert dut.bus_DB_out.value == 0xFF, "Drove the bus while disconnected"


@cocotb.test()
async def test_reset(dut: "DUT"):
    """RC clears the buffer to `$00`, and it fills again afterwards."""
    await setup(dut)
    await fill(dut, 0x77)
    dut.register_clear_RC.value = 1
    await Timer(4, unit="ns")
    dut.register_clear_RC.value = 0
    assert await read(dut) == 0x00
    await fill(dut, 0x81)
    assert await read(dut) == 0x81
