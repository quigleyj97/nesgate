"""Tests for the MMC1 mapper chip (`mmc1`), against NESdev's description of
it: the serial load register, the four registers it loads, and the bank,
mirroring and chip enable outputs they give.
"""

from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

if TYPE_CHECKING:
    from mmc1 import Mmc1 as DUT

CONTROL, CHR_0, CHR_1, PRG = 0x8000, 0xA000, 0xC000, 0xE000

#: Control's PRG mode at power-on, and after a reset write
PRG_MODE_3 = 0b01100


async def settle():
    await Timer(100, unit="ps")


class Pins:
    """Runs CPU cycles on the chip's pins. Each is four metaclocks with M2
    low, then four with it high. Pins change on the metaclock's falling
    edge."""

    def __init__(self, dut: "DUT"):
        self.dut = dut

    async def start(self):
        dut = self.dut
        dut.clock_M2.value = 0
        dut.n_ROMSEL.value = 1
        dut.read_not_write_R_NOT_W.value = 1
        dut.cpu_address.value = 0
        dut.data_D0.value = 0
        dut.data_D7.value = 0
        dut.ppu_address.value = 0
        cocotb.start_soon(Clock(dut.metaclock, 2, unit="ns").start())
        await self._metaclocks(2)

    async def _metaclocks(self, count: int):
        for _ in range(count):
            await FallingEdge(self.dut.metaclock)

    async def cycle(self, address: int, data: int | None = None):
        """A read of `address`, or a write of `data` to it. The data isn't
        valid until halfway through M2, as with the 2A03."""
        dut = self.dut
        dut.cpu_address.value = (address >> 13) & 0b11
        dut.read_not_write_R_NOT_W.value = int(data is None)
        await self._metaclocks(4)
        stale = 0x00 if data is None else ~data & 0xFF
        dut.clock_M2.value = 1
        dut.n_ROMSEL.value = int(address < 0x8000)
        dut.data_D0.value = stale & 1
        dut.data_D7.value = stale >> 7
        await self._metaclocks(2)
        if data is not None:
            dut.data_D0.value = data & 1
            dut.data_D7.value = data >> 7
        await self._metaclocks(2)
        dut.clock_M2.value = 0
        dut.n_ROMSEL.value = 1
        await self._metaclocks(1)

    async def write(self, address: int, data: int):
        """A write, after the read that always comes before one, except in a
        read-modify-write instruction."""
        await self.cycle(0x8000)
        await self.cycle(address, data)

    async def load(self, address: int, value: int):
        """Load a register, with five writes."""
        for bit in range(5):
            await self.write(address, (value >> bit) & 1)

    async def prg_bank(self, address: int) -> int:
        self.dut.cpu_address.value = (address >> 13) & 0b11
        await settle()
        return int(self.dut.prg_address.value)

    async def prg_banks(self) -> tuple[int, int]:
        """The 16 KiB banks at $8000 and $C000."""
        return await self.prg_bank(0x8000), await self.prg_bank(0xC000)

    async def chr_banks(self) -> tuple[int, int]:
        """The 4 KiB banks at PPU $0000 and $1000."""
        banks = []
        for address in (0x0000, 0x1000):
            self.dut.ppu_address.value = address >> 10
            await settle()
            banks.append(int(self.dut.chr_address.value))
        return banks[0], banks[1]

    async def nametables(self) -> list[int]:
        """CIRAM A10 for each of the four nametables."""
        pages = []
        for table in range(4):
            self.dut.ppu_address.value = table
            await settle()
            pages.append(int(self.dut.CIRAM_A10.value))
        return pages


async def start(dut: "DUT") -> Pins:
    pins = Pins(dut)
    await pins.start()
    return pins


# The first test to run, so the registers are still as they power on
@cocotb.test()
async def test_power_on(dut: "DUT"):
    """It powers on with the last bank at $C000."""
    pins = await start(dut)
    assert await pins.prg_banks() == (0, 15)


@cocotb.test()
async def test_prg_modes(dut: "DUT"):
    """The PRG bank register, in each PRG mode."""
    pins = await start(dut)
    for bank in range(16):
        await pins.load(PRG, bank)
        for mode, expected in (
            (0, (bank & 0xE, bank | 1)),
            (1, (bank & 0xE, bank | 1)),
            (2, (0, bank)),
            (3, (bank, 15)),
        ):
            await pins.load(CONTROL, mode << 2)
            assert await pins.prg_banks() == expected, f"Bank {bank}, PRG mode {mode}"


@cocotb.test()
async def test_chr_modes(dut: "DUT"):
    """The CHR bank registers, in 8 KiB and 4 KiB mode."""
    pins = await start(dut)
    for bank_0, bank_1 in ((0, 31), (31, 0), (0b10101, 0b01010), (0b01010, 0b10101), (7, 24)):
        await pins.load(CHR_0, bank_0)
        await pins.load(CHR_1, bank_1)
        await pins.load(CONTROL, 0b01100)
        assert await pins.chr_banks() == (bank_0 & 0x1E, bank_0 | 1), "8 KiB mode"
        await pins.load(CONTROL, 0b11100)
        assert await pins.chr_banks() == (bank_0, bank_1), "4 KiB mode"


@cocotb.test()
async def test_mirroring(dut: "DUT"):
    """Each mirroring mode: one screen (low, then high), vertical, and
    horizontal."""
    pins = await start(dut)
    for mode, expected in enumerate(([0, 0, 0, 0], [1, 1, 1, 1], [0, 1, 0, 1], [0, 0, 1, 1])):
        await pins.load(CONTROL, PRG_MODE_3 | mode)
        assert await pins.nametables() == expected, f"Mirroring mode {mode}"


@cocotb.test()
async def test_fifth_write_loads(dut: "DUT"):
    """Nothing changes until the fifth write, whose address alone picks the
    register. The reads in between don't count, nor do writes below $8000."""
    pins = await start(dut)
    await pins.write(CONTROL, 0x80)
    await pins.load(PRG, 2)
    for address, bit in ((CONTROL, 1), (CHR_0, 0), (CHR_1, 1), (CONTROL, 0)):
        await pins.write(address, bit)
        await pins.write(0x6000, 1)
        assert await pins.prg_banks() == (2, 15)
    await pins.write(PRG, 0)
    assert await pins.prg_banks() == (5, 15)
    # The next load starts afresh
    await pins.load(PRG, 9)
    assert await pins.prg_banks() == (9, 15)


@cocotb.test()
async def test_reset_write(dut: "DUT"):
    """A write with D7 set, to any register, empties the load register and
    goes to PRG mode 3, and leaves the rest alone."""
    pins = await start(dut)
    for address in (CONTROL, CHR_0, CHR_1, PRG):
        await pins.load(CHR_0, 3)
        await pins.load(CHR_1, 12)
        await pins.load(PRG, 6)
        await pins.load(CONTROL, 0b10011)
        assert await pins.prg_banks() == (6, 7)
        for _ in range(4):
            await pins.write(PRG, 1)
        await pins.write(address, 0x81)
        assert await pins.prg_banks() == (6, 15)
        assert await pins.chr_banks() == (3, 12)
        assert await pins.nametables() == [0, 0, 1, 1]
        await pins.load(PRG, 10)
        assert await pins.prg_banks() == (10, 15), "The reset kept some of the last load's bits"


@cocotb.test()
async def test_consecutive_writes(dut: "DUT"):
    """The second of two writes in a row, as a read-modify-write instruction
    makes, doesn't shift, but its D7 still resets."""
    pins = await start(dut)
    await pins.write(CONTROL, 0x80)
    for bit in (1, 1, 0, 1, 0):
        await pins.write(PRG, bit)
        await pins.cycle(PRG, 1 - bit)
    assert await pins.prg_banks() == (0b01011, 15)

    # A write two cycles later does count
    await pins.load(PRG, 0b00100)
    assert await pins.prg_banks() == (0b00100, 15)

    await pins.load(CONTROL, 0)
    assert await pins.prg_banks() == (4, 5)
    await pins.write(PRG, 0x00)
    await pins.cycle(PRG, 0x80)
    assert await pins.prg_banks() == (4, 15), "The second write's reset was ignored"
    await pins.load(PRG, 7)
    assert await pins.prg_banks() == (7, 15)

    # INC on a $FF in ROM: the reset counts, and the $00 after it doesn't
    await pins.write(PRG, 0xFF)
    await pins.cycle(PRG, 0x00)
    await pins.load(PRG, 8)
    assert await pins.prg_banks() == (8, 15)


@cocotb.test()
async def test_chip_enables(dut: "DUT"):
    """The PRG ROM is enabled for reads of $8000-$FFFF, and the PRG RAM for
    any access to $6000-$7FFF, unless the PRG bank register's bit 4 is
    set."""
    pins = await start(dut)
    await pins.write(CONTROL, 0x80)
    for disabled in (0, 1):
        await pins.load(PRG, disabled << 4)
        for address in range(0x0000, 0x10000, 0x2000):
            for m2 in (0, 1):
                for read in (0, 1):
                    dut.clock_M2.value = m2
                    dut.cpu_address.value = (address >> 13) & 0b11
                    dut.n_ROMSEL.value = int(not (m2 and address >= 0x8000))
                    dut.read_not_write_R_NOT_W.value = read
                    await settle()
                    rom = m2 and read and address >= 0x8000
                    ram = m2 and address == 0x6000 and not disabled
                    where = f"${address:04X}, M2={m2}, R/W={read}, RAM disable={disabled}"
                    assert dut.prg_rom_n_CE.value == (not rom), f"PRG ROM /CE at {where}"
                    assert dut.prg_ram_CE.value == bool(ram), f"PRG RAM CE at {where}"
        dut.clock_M2.value = 0
        dut.n_ROMSEL.value = 1
        dut.read_not_write_R_NOT_W.value = 1
        # Finish the last cycle above, and start the next load afresh
        await pins.write(CONTROL, 0x80)
