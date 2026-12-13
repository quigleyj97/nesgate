"""Tests for the gamepad report reader (`gamepad_report`).

It's built with its defaults, the DragonRise SNES-style gamepad's layout:
an 8-byte report, the axes in bytes 3 and 4 (`$00`, `$7F` or `$FF`), X, A,
B and Y in bits 4 to 7 of byte 5 (the low 4 bits are `$F`), and L, R,
Select and Start in bits 0, 1, 4 and 5 of byte 6. The tests check:

- A, B, Select and Start, and the D-pad from the axes (diagonals too), come
  out as the standard controller's buttons; X, Y, L and R don't.
- The buttons hold until the next report, a report too short to hold them
  all is ignored, and nothing is pressed while the host isn't connected.
"""

from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

if TYPE_CHECKING:
    from gamepad_report import GamepadReport as DUT

# The standard controller's buttons, by bit
A, B, SELECT, START, UP, DOWN, LEFT, RIGHT = (1 << bit for bit in range(8))


def report(x: int = 0x7F, y: int = 0x7F, face: int = 0, shoulder: int = 0) -> bytes:
    """A DragonRise report: `face` is X, A, B, Y in bits 0 to 3, `shoulder`
    is L, R, -, -, Select, Start in bits 0 to 5"""
    return bytes([0x01, 0x7F, 0x7F, x, y, 0x0F | face << 4, shoulder, 0x00])


async def setup(dut: "DUT"):
    Clock(dut.clock, 10, unit="ns").start()
    dut.connected.value = 1
    dut.report_data.value = 0
    dut.report_length.value = 0
    dut.report_valid.value = 0
    await FallingEdge(dut.clock)


async def send(dut: "DUT", data: bytes) -> int:
    """Send a report, and return the buttons after it"""
    dut.report_data.value = int.from_bytes(data.ljust(8, b"\x00"), "little")
    dut.report_length.value = len(data)
    dut.report_valid.value = 1
    await FallingEdge(dut.clock)
    dut.report_valid.value = 0
    await FallingEdge(dut.clock)
    return int(dut.buttons.value)


@cocotb.test()
async def test_buttons(dut: "DUT"):
    """A, B, Select and Start; not X, Y, L or R"""
    await setup(dut)
    assert await send(dut, report()) == 0
    assert await send(dut, report(face=0b0010)) == A
    assert await send(dut, report(face=0b0100)) == B
    assert await send(dut, report(shoulder=0b010000)) == SELECT
    assert await send(dut, report(shoulder=0b100000)) == START
    assert await send(dut, report(face=0b1001, shoulder=0b000011)) == 0
    assert await send(dut, report(face=0b1111, shoulder=0b110011)) == A | B | SELECT | START


@cocotb.test()
async def test_d_pad(dut: "DUT"):
    """The axes: low is up or left, high is down or right, in between is
    neither"""
    await setup(dut)
    assert await send(dut, report(x=0x00)) == LEFT
    assert await send(dut, report(x=0xFF)) == RIGHT
    assert await send(dut, report(y=0x00)) == UP
    assert await send(dut, report(y=0xFF)) == DOWN
    assert await send(dut, report(x=0x00, y=0xFF)) == LEFT | DOWN
    assert await send(dut, report(x=0xFF, y=0x00, face=0b0010)) == RIGHT | UP | A
    for centre in (0x40, 0x7F, 0x80, 0xBF):
        assert await send(dut, report(x=centre, y=centre)) == 0
    assert await send(dut, report(x=0x3F, y=0xC0)) == LEFT | DOWN


@cocotb.test()
async def test_holding(dut: "DUT"):
    """Buttons hold between reports, and a short report is ignored"""
    await setup(dut)
    assert await send(dut, report(x=0x00, face=0b0110)) == LEFT | A | B
    for _ in range(10):
        await FallingEdge(dut.clock)
    assert int(dut.buttons.value) == LEFT | A | B
    assert await send(dut, report()[:6]) == LEFT | A | B
    assert await send(dut, report()) == 0


@cocotb.test()
async def test_disconnected(dut: "DUT"):
    """Nothing is pressed while the host isn't connected"""
    await setup(dut)
    assert await send(dut, report(face=0b0010, shoulder=0b100000)) == A | START
    dut.connected.value = 0
    await FallingEdge(dut.clock)
    await FallingEdge(dut.clock)
    assert int(dut.buttons.value) == 0
    assert await send(dut, report(face=0b0010)) == 0
    dut.connected.value = 1
    assert await send(dut, report(face=0b0100)) == B
