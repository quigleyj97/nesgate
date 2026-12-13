"""Tests for the SxROM cartridge boards (`sxrom`).

The MMC1's own testbench covers its registers. These check the rest of the
board against NESdev's description of each one: the PRG ROM, PRG RAM and CHR
on the connector's buses, and what the MMC1's spare CHR lines do. The
`GENERIC_*` variables say which board this is.
"""

import os
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

if TYPE_CHECKING:
    from sxrom import Sxrom as DUT


def flag(name: str) -> bool:
    return os.getenv(f"GENERIC_{name}", "false") == "true"


PRG_RAM_SIZE = int(os.getenv("GENERIC_prg_ram_size", "8192"))
CHR_RAM = flag("chr_ram")
PRG_ROM_512K = flag("prg_rom_512k")
PRG_UNBANKED = flag("prg_unbanked")
SNROM = CHR_RAM and PRG_RAM_SIZE == 0x2000 and not PRG_ROM_512K

CONTROL, CHR_0, CHR_1, PRG = 0x8000, 0xA000, 0xC000, 0xE000

#: The CHR bank register's bits that pick the PRG RAM bank, low bit first
PRG_RAM_BANK_BITS = {0: (), 0x2000: (), 0x4000: (3,) if CHR_RAM else (4,), 0x8000: (2, 3)}[PRG_RAM_SIZE]


async def settle():
    await Timer(100, unit="ps")


class Connector:
    """Runs CPU and PPU cycles on the cartridge connector. The ROMs answer
    with a byte made from their address."""

    def __init__(self, dut: "DUT"):
        self.dut = dut

    async def start(self):
        dut = self.dut
        dut.clock_M2.value = 0
        dut.n_ROMSEL.value = 1
        dut.read_not_write_R_NOT_W.value = 1
        dut.cpu_address.value = 0
        dut.cpu_data_in.value = 0xFF
        dut.ppu_address.value = 0x2000
        dut.n_PA13.value = 0
        dut.n_RD.value = 1
        dut.n_WR.value = 1
        dut.ppu_data_in.value = 0xFF
        dut.prg_rom_data.value = 0x5A
        dut.chr_rom_data.value = 0xA5
        cocotb.start_soon(Clock(dut.metaclock, 2, unit="ns").start())
        await self._metaclocks(2)
        # Start from known registers: earlier tests leave theirs
        await self.cpu_write(CONTROL, 0x80)
        await self.load(CONTROL, 0b01100)
        for register in (CHR_0, CHR_1, PRG):
            await self.load(register, 0)

    async def _metaclocks(self, count: int):
        for _ in range(count):
            await FallingEdge(self.dut.metaclock)

    async def _cpu_cycle(self, address: int, data: int | None) -> int | None:
        """A CPU cycle. Returns what the cartridge drove on the data bus at
        its end, or None if it had let go of it."""
        dut = self.dut
        dut.cpu_address.value = address & 0x7FFF
        dut.read_not_write_R_NOT_W.value = int(data is None)
        await self._metaclocks(2)
        dut.clock_M2.value = 1
        dut.n_ROMSEL.value = int(address < 0x8000)
        dut.cpu_data_in.value = 0xFF if data is None else data
        await self._metaclocks(3)
        driven = int(dut.cpu_data_out.value) if dut.cpu_data_enable.value == 1 else None
        if driven is None:
            assert dut.cpu_data_out.value == 0xFF, "Didn't release the data bus"
        self.prg_rom_address = int(dut.prg_rom_address.value)
        dut.clock_M2.value = 0
        dut.n_ROMSEL.value = 1
        await self._metaclocks(2)
        assert dut.cpu_data_enable.value == 0, "Drove the data bus with M2 low"
        return driven

    async def cpu_read(self, address: int) -> int | None:
        return await self._cpu_cycle(address, None)

    async def cpu_write(self, address: int, data: int):
        """A write, after a read, so the MMC1 doesn't ignore it."""
        await self.cpu_read(0x0000)
        assert await self._cpu_cycle(address, data) is None, "Drove the data bus during a write"

    async def load(self, register: int, value: int):
        for bit in range(5):
            await self.cpu_write(register, (value >> bit) & 1)

    async def _ppu_address(self, address: int):
        self.dut.ppu_address.value = address
        self.dut.n_PA13.value = int(not address & 0x2000)
        await self._metaclocks(2)

    async def ppu_read(self, address: int) -> int | None:
        dut = self.dut
        await self._ppu_address(address)
        assert dut.ppu_data_enable.value == 0, "Drove the AD bus without /RD"
        dut.n_RD.value = 0
        await self._metaclocks(2)
        driven = int(dut.ppu_data_out.value) if dut.ppu_data_enable.value == 1 else None
        if driven is None:
            assert dut.ppu_data_out.value == 0xFF, "Didn't release the AD bus"
        dut.n_RD.value = 1
        await self._metaclocks(1)
        return driven

    async def ppu_write(self, address: int, data: int):
        dut = self.dut
        await self._ppu_address(address)
        dut.ppu_data_in.value = data
        dut.n_WR.value = 0
        await self._metaclocks(2)
        dut.n_WR.value = 1
        await self._metaclocks(1)


async def start(dut: "DUT") -> Connector:
    connector = Connector(dut)
    await connector.start()
    return connector


@cocotb.test()
async def test_prg_rom(dut: "DUT"):
    """The CPU reads the PRG ROM at $8000-$FFFF, in the MMC1's banks, or
    straight through if it's unbanked."""
    cart = await start(dut)
    for bank in (0, 5, 10, 15):
        await cart.load(PRG, bank)
        for address in (0x8000, 0x9234, 0xBFFF, 0xC000, 0xF678, 0xFFFF):
            assert await cart.cpu_read(address) == 0x5A
            if PRG_UNBANKED:
                expected = address - 0x8000
            else:
                expected = (bank if address < 0xC000 else 15) << 14 | address & 0x3FFF
            assert cart.prg_rom_address == expected, f"${address:04X} in bank {bank} is ROM ${cart.prg_rom_address:05X}"


@cocotb.test()
async def test_outer_prg_bank(dut: "DUT"):
    """CHR bank bit 4 picks the 256 KiB half of a 512 KiB PRG ROM, for the
    fixed bank too, and does nothing to a smaller one's address."""
    cart = await start(dut)
    for outer in (0, 1, 0):
        await cart.load(CHR_0, outer << 4)
        for address, bank in ((0x8000, 0), (0xC000, 0 if PRG_UNBANKED else 15)):
            await cart.cpu_read(address)
            assert cart.prg_rom_address >> 18 == (outer if PRG_ROM_512K else 0)
            if not PRG_UNBANKED:
                assert (cart.prg_rom_address >> 14) & 0xF == bank


@cocotb.test()
async def test_prg_ram(dut: "DUT"):
    """$6000-$7FFF is PRG RAM if the board has any, and only there. The PRG
    bank register's bit 4 disables it, for reads and writes."""
    cart = await start(dut)
    has_ram = PRG_RAM_SIZE > 0
    contents = {0x6000: 0x12, 0x6001: 0x34, 0x7234: 0x56, 0x7FFF: 0x78}
    for address, data in contents.items():
        await cart.cpu_write(address, data)
    # None of these is PRG RAM, so they don't change it
    for address in (0x0000, 0x1FFF, 0x2000, 0x4000, 0x5FFF):
        await cart.cpu_write(address, 0x99)
        assert await cart.cpu_read(address) is None, f"Drove the bus at ${address:04X}"
    for address, data in contents.items():
        assert await cart.cpu_read(address) == (data if has_ram else None), f"${address:04X}"

    await cart.load(PRG, 0b10000)
    await cart.cpu_write(0x6000, 0xEE)
    assert await cart.cpu_read(0x6000) is None, "Read the PRG RAM while it was disabled"
    await cart.load(PRG, 0)
    assert await cart.cpu_read(0x6000) == (0x12 if has_ram else None), "Wrote the PRG RAM while it was disabled"


@cocotb.test()
async def test_chr_lines_and_prg_ram(dut: "DUT"):
    """What each CHR bank register value does to the PRG RAM: it picks the
    bank on boards with more than 8 KiB, bit 4 disables it on SNROM, and
    otherwise it does nothing."""
    cart = await start(dut)
    if PRG_RAM_SIZE == 0:
        return

    def bank(value: int) -> int:
        return sum((value >> bit & 1) << index for index, bit in enumerate(PRG_RAM_BANK_BITS))

    for number in range(PRG_RAM_SIZE // 0x2000):
        value = sum((number >> index & 1) << bit for index, bit in enumerate(PRG_RAM_BANK_BITS))
        await cart.load(CHR_0, value)
        await cart.cpu_write(0x6ABC, 0x40 + number)
    for value in range(32):
        await cart.load(CHR_0, value)
        expected = None if SNROM and value & 0x10 else 0x40 + bank(value)
        assert await cart.cpu_read(0x6ABC) == expected, f"CHR bank {value:05b}"


@cocotb.test()
async def test_chr(dut: "DUT"):
    """PPU $0000-$1FFF is CHR, in the MMC1's banks: ROM, which writes don't
    reach, or 8 KiB of RAM, which only has the register's low bit."""
    cart = await start(dut)
    await cart.load(CONTROL, 0b11100)
    if not CHR_RAM:
        for bank_0, bank_1 in ((0, 1), (31, 0), (10, 21)):
            await cart.load(CHR_0, bank_0)
            await cart.load(CHR_1, bank_1)
            for address in (0x0000, 0x0ABC, 0x1000, 0x1FFF):
                assert await cart.ppu_read(address) == 0xA5
                bank = bank_1 if address & 0x1000 else bank_0
                assert int(dut.chr_rom_address.value) == bank << 12 | address & 0xFFF
        return

    await cart.load(CHR_0, 0)
    await cart.load(CHR_1, 1)
    contents = {0x0000: 0x11, 0x0ABC: 0x22, 0x1000: 0x33, 0x1ABC: 0x44, 0x1FFF: 0x55}
    for address, data in contents.items():
        await cart.ppu_write(address, data)
    # The nametables aren't on the cartridge
    await cart.ppu_write(0x2000, 0x99)
    for address, data in contents.items():
        assert await cart.ppu_read(address) == data, f"CHR ${address:04X}"
    # Swap the two halves
    await cart.load(CHR_0, 1)
    await cart.load(CHR_1, 0)
    for address, data in contents.items():
        assert await cart.ppu_read(address ^ 0x1000) == data, f"CHR ${address:04X}, swapped"


@cocotb.test()
async def test_nametables(dut: "DUT"):
    """The nametables are the console's RAM, mirrored by the MMC1."""
    cart = await start(dut)
    for mode, expected in ((0, 0b0000), (1, 0b1111), (2, 0b1010), (3, 0b1100)):
        await cart.load(CONTROL, 0b01100 | mode)
        for table in range(4):
            assert await cart.ppu_read(0x2000 | table << 10) is None, "Drove the AD bus for a nametable"
            assert dut.CIRAM_n_CE.value == 0
            assert dut.CIRAM_A10.value == expected >> table & 1, f"Mode {mode}, nametable {table}"
    await cart.ppu_read(0x0000)
    assert dut.CIRAM_n_CE.value == 1


@cocotb.test()
async def test_no_irq(dut: "DUT"):
    """The MMC1 never interrupts."""
    await start(dut)
    await settle()
    assert dut.n_IRQ.value == 1
