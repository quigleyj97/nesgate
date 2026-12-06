"""Tests for the standard controller (`standard_controller`), against
NESdev's description of the standard controller and its CD4021: the buttons
load while the strobe is high, each rising edge of the port's clock shifts
the next one onto D0 (A, B, Select, Start, Up, Down, Left, Right), a pressed
button reads low on the line, and once all eight are out, the grounded serial
input makes the line low. D3 and D4 are pulled high.
"""

from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

if TYPE_CHECKING:
    from standard_controller import StandardController as DUT


async def start(dut: "DUT"):
    dut.buttons.value = 0
    dut.strobe.value = 0
    dut.clock.value = 1
    cocotb.start_soon(Clock(dut.metaclock, 2, unit="ns").start())
    await FallingEdge(dut.metaclock)


async def strobe(dut: "DUT", buttons: int):
    dut.buttons.value = buttons
    dut.strobe.value = 1
    await ClockCycles(dut.metaclock, 3, rising=False)
    dut.strobe.value = 0
    await ClockCycles(dut.metaclock, 2, rising=False)


async def read(dut: "DUT") -> int:
    """One read of the port: the line's level as the clock falls, then the
    clock rises again."""
    dut.clock.value = 0
    await ClockCycles(dut.metaclock, 3, rising=False)
    line = int(dut.controller_data.value)
    assert line & 0b11110 == 0b11110, f"D1-D4 aren't high: {line:05b}"
    dut.clock.value = 1
    await ClockCycles(dut.metaclock, 3, rising=False)
    return line & 1


@cocotb.test()
async def test_buttons_in_order(dut: "DUT"):
    """Each pattern of buttons reads out A first, pressed as low, and every
    read after the eighth is low."""
    await start(dut)
    for buttons in (0x00, 0xFF, 0x01, 0x80, 0x5A, 0xA5, 0x18):
        await strobe(dut, buttons)
        lines = [await read(dut) for _ in range(10)]
        expected = [0 if buttons >> bit & 1 else 1 for bit in range(8)] + [0, 0]
        assert lines == expected, f"Buttons {buttons:08b} read {lines}"


@cocotb.test()
async def test_strobe_held(dut: "DUT"):
    """While the strobe is high the register keeps loading, so every read
    gives A, and it follows the button."""
    await start(dut)
    dut.strobe.value = 1
    for buttons in (0x01, 0x00, 0xFE, 0xFF):
        dut.buttons.value = buttons
        await ClockCycles(dut.metaclock, 2, rising=False)
        for _ in range(3):
            assert await read(dut) == (0 if buttons & 1 else 1), f"Buttons {buttons:08b}"
