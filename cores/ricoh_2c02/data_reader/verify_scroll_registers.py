"""Tests for the scroll registers (`scroll_registers`), NESdev's `t` and `x`.

Each write is checked against NESdev's PPU scrolling page:

- `$PPUCTRL`: `t: ...GH.. ........ <- d: ......GH`
- First `$PPUSCROLL`: `t: ....... ...ABCDE <- d: ABCDE...`, `x <- d: .....FGH`
- Second `$PPUSCROLL`: `t: FGH..AB CDE..... <- d: ABCDEFGH`
- First `$PPUADDR`: `t: .CDEFGH ........ <- d: ..CDEFGH`, clearing bit 14
- Second `$PPUADDR`: `t: ....... ABCDEFGH <- d: ABCDEFGH`

The write toggle that picks the first or second write lives in the register
decoder, so the testbench drives the strobes directly.
"""

import random
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

if TYPE_CHECKING:
    from scroll_registers import ScrollRegisters as DUT

STROBES = ("write_W0", "write_W5_1", "write_W5_2", "write_W6_1", "write_W6_2")


def model(t: int, x: int, strobe: str, d: int) -> tuple[int, int]:
    """NESdev's effect of a write on `t` and `x`."""
    if strobe == "write_W0":
        t = (t & ~0x0C00) | (d & 0x03) << 10
    elif strobe == "write_W5_1":
        t = (t & ~0x001F) | d >> 3
        x = d & 0x07
    elif strobe == "write_W5_2":
        t = (t & ~0x73E0) | (d & 0x07) << 12 | (d & 0xF8) << 2
    elif strobe == "write_W6_1":
        t = (t & ~0x7F00) | (d & 0x3F) << 8
    else:
        t = (t & ~0x00FF) | d
    return t, x


def read_t(dut: "DUT") -> int:
    return (
        int(dut.tile_h_TH.value)
        | int(dut.tile_v_TV.value) << 5
        | int(dut.name_table_h_NTH.value) << 10
        | int(dut.name_table_v_NTV.value) << 11
        | int(dut.fine_v_FV.value) << 12
    )


async def setup(dut: "DUT"):
    for name in STROBES:
        getattr(dut, name).value = 0
    dut.register_clear_RC.value = 0
    dut.bus_DB_in.value = 0xFF
    cocotb.start_soon(Clock(dut.metaclock, 2, unit="ns").start())
    await FallingEdge(dut.metaclock)


async def write(dut: "DUT", strobe: str, d: int):
    """A write: the data on the bus while the strobe is high, then the bus
    changing once it's over."""
    dut.bus_DB_in.value = d
    getattr(dut, strobe).value = 1
    await Timer(20, unit="ns")
    getattr(dut, strobe).value = 0
    await Timer(4, unit="ns")
    dut.bus_DB_in.value = d ^ 0xFF
    await Timer(10, unit="ns")


@cocotb.test()
async def test_writes(dut: "DUT"):
    """Every write changes `t` and `x` as NESdev documents, and nothing else."""
    await setup(dut)
    random.seed(2002)
    t, x = 0, 0
    for _ in range(300):
        strobe = random.choice(STROBES)
        d = random.randrange(256)
        await write(dut, strobe, d)
        t, x = model(t, x, strobe, d)
        assert read_t(dut) == t, f"{strobe} {d:02X}: t {read_t(dut):04X}, expected {t:04X}"
        assert dut.fine_h_FH.value == x, f"{strobe} {d:02X}: x"


@cocotb.test()
async def test_2006_clears_bit_14(dut: "DUT"):
    """The first `$PPUADDR` write clears fine Y's top bit, even with D6 set."""
    await setup(dut)
    await write(dut, "write_W5_2", 0x07)
    assert dut.fine_v_FV.value == 7
    await write(dut, "write_W6_1", 0xFF)
    assert dut.fine_v_FV.value == 3


@cocotb.test()
async def test_register_clear(dut: "DUT"):
    """RC clears `t` and `x`, and writes while it's high are lost."""
    await setup(dut)
    for strobe in STROBES:
        await write(dut, strobe, 0xFF)
    # The first $PPUADDR write clears bit 14 again
    assert read_t(dut) == 0x3FFF
    dut.register_clear_RC.value = 1
    await Timer(4, unit="ns")
    assert read_t(dut) == 0 and dut.fine_h_FH.value == 0, "RC didn't clear"
    for strobe in STROBES:
        await write(dut, strobe, 0xFF)
    dut.register_clear_RC.value = 0
    await Timer(4, unit="ns")
    assert read_t(dut) == 0 and dut.fine_h_FH.value == 0, "A write during RC stuck"
    await write(dut, "write_W5_1", 0xFF)
    assert dut.fine_h_FH.value == 7, "Writes didn't work after RC"
