"""Tests for `$PPUCTRL` and `$PPUMASK` (`control_registers`), against NESdev's PPU
registers page.

`$PPUCTRL`: bit 2 the VRAM address increment (1 or 32), bit 3 the sprite
pattern table, bit 4 the background's, bit 5 the sprite size, bit 6 the
EXT pins' direction (0 reads them), bit 7 the NMI enable. `$PPUMASK`: bit 0
grayscale, bits 1 and 2 show the background and sprites in the left 8 pixels,
bits 3 and 4 enable them, bits 5-7 emphasize red, green and blue.

The register clear after reset clears both registers and holds them clear,
so writes don't take until it ends.
"""

from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

if TYPE_CHECKING:
    from control_registers import ControlRegisters as DUT

#: The metaclock's period, in ns
METACLOCK_PERIOD = 2

#: Each register's outputs, by bit, and whether each is active when the bit
#: is set (rather than clear)
CTRL0 = {
    2: ("increment_32_I_1_32", True),
    3: ("sprite_table_OBSEL", True),
    4: ("background_table_BGSEL", True),
    5: ("sprite_size_O_8_16", True),
    6: ("ext_select_EXT_SELECT", False),
    7: ("enable_nmi_VBL", True),
}
CTRL1 = {
    0: ("grayscale_BnW", True),
    1: ("clip_background_BGCLIP", False),
    2: ("clip_objects_OBCLIP", False),
    3: ("background_enable_BGE", True),
    4: ("objects_enable_OBE", True),
    5: ("tint_red_TR", True),
    6: ("tint_green_TG", True),
    7: ("tint_blue_TB", True),
}


async def setup(dut: "DUT"):
    dut.write_W0.value = 0
    dut.write_W1.value = 0
    dut.bus_DB_in.value = 0
    dut.register_clear_RC.value = 1
    cocotb.start_soon(Clock(dut.metaclock, METACLOCK_PERIOD, unit="ns").start())
    await FallingEdge(dut.metaclock)
    await Timer(4 * METACLOCK_PERIOD, unit="ns")
    dut.register_clear_RC.value = 0


async def wait(cycles: int = 1):
    await Timer(cycles * METACLOCK_PERIOD, unit="ns")


def outputs(dut: "DUT", bits: dict[int, tuple[str, bool]]) -> int:
    """The register's value, as its outputs show it."""
    value = 0
    for bit, (name, active_when_set) in bits.items():
        if int(getattr(dut, name).value) == int(active_when_set):
            value |= 1 << bit
    return value


async def write(dut: "DUT", strobe: str, value: int, length: int = 4) -> list[int]:
    """Write a register for `length` metaclock cycles, then end the write and
    leave the bus as it was. Returns `$PPUCTRL`'s and `$PPUMASK`'s outputs after
    the write's first cycle."""
    dut.bus_DB_in.value = value
    getattr(dut, strobe).value = 1
    await wait()
    during = [outputs(dut, CTRL0), outputs(dut, CTRL1)]
    await wait(length - 1)
    getattr(dut, strobe).value = 0
    await wait(2)
    return during


@cocotb.test()
async def test_each_bit(dut: "DUT"):
    """Each bit of each register reaches its own output."""
    await setup(dut)
    for strobe, bits in (("write_W0", CTRL0), ("write_W1", CTRL1)):
        for bit in bits:
            await write(dut, strobe, 1 << bit)
            assert outputs(dut, bits) == 1 << bit, (strobe, bit)
        await write(dut, strobe, 0xFF)
        assert outputs(dut, bits) == sum(1 << bit for bit in bits), strobe
        await write(dut, strobe, 0)
        assert outputs(dut, bits) == 0, strobe


@cocotb.test()
async def test_registers_are_separate(dut: "DUT"):
    """Writing one register leaves the other alone."""
    await setup(dut)
    await write(dut, "write_W0", 0xA4)
    await write(dut, "write_W1", 0x5B)
    assert outputs(dut, CTRL0) == 0xA4
    assert outputs(dut, CTRL1) == 0x5B
    dut.bus_DB_in.value = 0xFF
    await wait(4)
    assert (outputs(dut, CTRL0), outputs(dut, CTRL1)) == (0xA4, 0x5B), "Took the bus without a write"


@cocotb.test()
async def test_some_bits_wait_for_the_write_to_end(dut: "DUT"):
    """The NMI enable, the EXT direction, grayscale and blue emphasis change
    during the write; the other bits only once it has ended."""
    await setup(dut)
    during = await write(dut, "write_W0", 0xFC)
    assert during[0] == 0xC0
    assert outputs(dut, CTRL0) == 0xFC
    during = await write(dut, "write_W1", 0xFF)
    assert during[1] == 0x81
    assert outputs(dut, CTRL1) == 0xFF


@cocotb.test()
async def test_black(dut: "DUT"):
    """BLACK (rendering disabled) is high unless the background or the
    sprites are enabled."""
    await setup(dut)
    for value, black in ((0x00, 1), (0x08, 0), (0x10, 0), (0x18, 0), (0xE7, 1)):
        await write(dut, "write_W1", value)
        assert dut.black_BLACK.value == black, hex(value)


@cocotb.test()
async def test_register_clear(dut: "DUT"):
    """The register clear zeroes both registers, and writes don't take while
    it lasts."""
    await setup(dut)
    await write(dut, "write_W0", 0xFF)
    await write(dut, "write_W1", 0xFF)
    dut.register_clear_RC.value = 1
    await wait(2)
    assert (outputs(dut, CTRL0), outputs(dut, CTRL1)) == (0, 0)
    await write(dut, "write_W0", 0xFF)
    await write(dut, "write_W1", 0xFF)
    assert (outputs(dut, CTRL0), outputs(dut, CTRL1)) == (0, 0), "Took a write during the clear"
    dut.register_clear_RC.value = 0
    await write(dut, "write_W1", 0x18)
    assert outputs(dut, CTRL1) == 0x18
