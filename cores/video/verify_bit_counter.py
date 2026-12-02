"""Tests for the population count (`bit_counter`), over every 8-bit input."""

from typing import TYPE_CHECKING

import cocotb
from cocotb.triggers import Timer

if TYPE_CHECKING:
    from bit_counter import BitCounter as DUT


@cocotb.test()
async def verify_every_byte(dut: "DUT"):
    for value in range(256):
        dut.input_data.value = value
        await Timer(1, unit="ns")
        assert dut.count.value == value.bit_count(), f"{value:#04x}"
