"""Tests for the register decoder (`ppu_register_decoder`), against NESdev's
PPU registers page.

Each CPU access to `$PPUCTRL`-`$PPUDATA` raises its register's strobe for as long
as `/CS` is low. `$PPUSCROLL` and `$PPUADDR` share the write toggle (`w`): writes
alternate between first and second, reading `$PPUSTATUS` resets it, and so does
the register clear after reset.
"""

from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

if TYPE_CHECKING:
    from ppu_register_decoder import PpuRegisterDecoder as DUT

#: The metaclock's period, in ns
METACLOCK_PERIOD = 2

STROBES = [
    "write_W0",
    "write_W1",
    "read_R2",
    "write_W3",
    "write_W4",
    "read_R4",
    "write_W5_1",
    "write_W5_2",
    "write_W6_1",
    "write_W6_2",
    "write_W7",
    "read_R7",
]


async def setup(dut: "DUT"):
    dut.register_select_RS.value = 0
    dut.read_not_write_R_NOT_W.value = 1
    dut.chip_select_CS.value = 0
    dut.register_clear_RC.value = 1
    cocotb.start_soon(Clock(dut.metaclock, METACLOCK_PERIOD, unit="ns").start())
    await FallingEdge(dut.metaclock)
    await Timer(4 * METACLOCK_PERIOD, unit="ns")
    dut.register_clear_RC.value = 0
    await Timer(2 * METACLOCK_PERIOD, unit="ns")


def high_strobes(dut: "DUT") -> set[str]:
    return {name for name in STROBES if getattr(dut, name).value == 1}


async def access(dut: "DUT", register: int, read: bool, length: int = 6) -> list[set[str]]:
    """Access a register for `length` metaclock cycles. Returns the strobes
    that were high, cycle by cycle."""
    dut.register_select_RS.value = register
    dut.read_not_write_R_NOT_W.value = int(read)
    await Timer(METACLOCK_PERIOD, unit="ns")
    assert high_strobes(dut) == set(), "A strobe before /CS"
    dut.chip_select_CS.value = 1
    seen = []
    for _ in range(length):
        await Timer(METACLOCK_PERIOD, unit="ns")
        seen.append(high_strobes(dut))
    dut.chip_select_CS.value = 0
    await Timer(METACLOCK_PERIOD, unit="ns")
    assert high_strobes(dut) == set(), "A strobe after /CS"
    dut.read_not_write_R_NOT_W.value = 1
    await Timer(2 * METACLOCK_PERIOD, unit="ns")
    return seen


async def strobe(dut: "DUT", register: int, read: bool) -> set[str]:
    """The strobes an access raises, checking they hold for all of it."""
    seen = await access(dut, register, read)
    assert all(s == seen[0] for s in seen), f"Changed during the access: {seen}"
    return seen[0]


@cocotb.test()
async def test_each_register(dut: "DUT"):
    """Every register read and write raises its own strobe, or none for the
    write-only and read-only registers. The data pins turn around for reads
    (`RD`) and writes (`WR`)."""
    await setup(dut)
    expected = {
        (0, False): {"write_W0"},
        (1, False): {"write_W1"},
        (2, True): {"read_R2"},
        (3, False): {"write_W3"},
        (4, False): {"write_W4"},
        (4, True): {"read_R4"},
        (7, False): {"write_W7"},
        (7, True): {"read_R7"},
    }
    for register in range(8):
        for read in (False, True):
            if register in (5, 6) and not read:
                continue
            assert await strobe(dut, register, read) == expected.get((register, read), set()), (register, read)
    dut.read_not_write_R_NOT_W.value = 1
    dut.chip_select_CS.value = 1
    await Timer(METACLOCK_PERIOD, unit="ns")
    assert (dut.cpu_read_RD.value, dut.cpu_write_WR.value) == (1, 0)
    dut.read_not_write_R_NOT_W.value = 0
    await Timer(METACLOCK_PERIOD, unit="ns")
    assert (dut.cpu_read_RD.value, dut.cpu_write_WR.value) == (0, 1)
    dut.chip_select_CS.value = 0
    await Timer(METACLOCK_PERIOD, unit="ns")
    assert (dut.cpu_read_RD.value, dut.cpu_write_WR.value) == (0, 0)


@cocotb.test()
async def test_write_toggle(dut: "DUT"):
    """`$PPUSCROLL` and `$PPUADDR` writes alternate between first and second, and the
    two registers share the toggle."""
    await setup(dut)
    assert await strobe(dut, 5, False) == {"write_W5_1"}
    assert await strobe(dut, 5, False) == {"write_W5_2"}
    assert await strobe(dut, 6, False) == {"write_W6_1"}
    assert await strobe(dut, 6, False) == {"write_W6_2"}
    assert await strobe(dut, 5, False) == {"write_W5_1"}
    assert await strobe(dut, 6, False) == {"write_W6_2"}


@cocotb.test()
async def test_other_accesses_keep_the_toggle(dut: "DUT"):
    """Accesses to other registers, and reads of `$PPUSCROLL`/`$PPUADDR`, leave the
    toggle alone."""
    await setup(dut)
    assert await strobe(dut, 6, False) == {"write_W6_1"}
    for register in (0, 1, 3, 4, 7):
        await strobe(dut, register, False)
    for register in (5, 6, 7, 4):
        await strobe(dut, register, True)
    assert await strobe(dut, 6, False) == {"write_W6_2"}


@cocotb.test()
async def test_read_2002_resets_toggle(dut: "DUT"):
    """Reading `$PPUSTATUS` resets the toggle, so the next write is a first."""
    await setup(dut)
    assert await strobe(dut, 5, False) == {"write_W5_1"}
    await strobe(dut, 2, True)
    assert await strobe(dut, 5, False) == {"write_W5_1"}
    assert await strobe(dut, 6, False) == {"write_W6_2"}


@cocotb.test()
async def test_register_clear_resets_toggle(dut: "DUT"):
    """The register clear after reset resets the toggle too."""
    await setup(dut)
    assert await strobe(dut, 6, False) == {"write_W6_1"}
    dut.register_clear_RC.value = 1
    await Timer(2 * METACLOCK_PERIOD, unit="ns")
    dut.register_clear_RC.value = 0
    assert await strobe(dut, 6, False) == {"write_W6_1"}


@cocotb.test()
async def test_long_and_short_writes(dut: "DUT"):
    """However long a write lasts, the toggle flips once, when it ends."""
    await setup(dut)
    for length in (1, 2, 30):
        seen = await access(dut, 6, False, length)
        assert seen == [{"write_W6_1"}] * length
        seen = await access(dut, 6, False, length)
        assert seen == [{"write_W6_2"}] * length
