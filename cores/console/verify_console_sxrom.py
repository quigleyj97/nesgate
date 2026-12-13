"""Tests for the whole console (`console`) with an SxROM board plugged in.

The MMC1's and the board's own testbenches cover what they do. These check
that real programs can use them, with the 2A03's and 2C02's bus timing: bank
switching, read-modify-write instructions on the MMC1, PRG RAM, and CHR RAM
and the mirroring through the PPU. The board is an SNROM: 256 KiB of PRG ROM,
and 8 KiB each of PRG and CHR RAM (`-gmapper=1 -gchr_ram=true`).
"""

from typing import TYPE_CHECKING

import cocotb

from cores.console.harness import RESET_VECTOR, RESULTS, Assembler, ConsoleHarness
from cores.console.programs import PPUADDR, PPUDATA, PPUSTATUS

if TYPE_CHECKING:
    from console import Console as DUT

PRG_BANK = 0x4000
PRG_BANKS = 16
#: Where each bank has its own number, plus `BANK_TAG`
BANK_NUMBER = 0x3000
BANK_TAG = 0x40

CONTROL, CHR_0, PRG = 0x8000, 0xA000, 0xE000


def program() -> Assembler:
    """An empty program for the last bank, which is at $C000 at power-on."""
    code = Assembler(0xC000).label("reset")
    code.emit(0x78)  # SEI
    code.ldx_imm(0xFF).emit(0x9A)  # TXS
    return code


def load(code: Assembler, register: int, value: int):
    """Load one of the MMC1's registers, as games do."""
    code.lda_imm(value)
    for bit in range(5):
        if bit:
            code.emit(0x4A)  # LSR A
        code.sta(register)


def report(code: Assembler, address: int):
    code.lda(address).sta(RESULTS)


async def boot(dut: "DUT", code: Assembler) -> ConsoleHarness:
    code.label("done").jmp("done")
    harness = ConsoleHarness(dut)
    rom = bytearray(PRG_BANKS * PRG_BANK)
    for bank in range(PRG_BANKS):
        rom[bank * PRG_BANK + BANK_NUMBER] = BANK_TAG + bank
    last = (PRG_BANKS - 1) * PRG_BANK
    assembled = code.assemble()
    rom[last : last + len(assembled)] = assembled
    vector = last + RESET_VECTOR - 0xC000
    rom[vector : vector + 2] = code.labels["reset"].to_bytes(2, "little")
    harness.cartridge.prg = rom
    await harness.start()
    return harness


@cocotb.test()
async def test_prg_banks(dut: "DUT"):
    """The program switches the bank at $8000, with its own at $C000."""
    code = program()
    for bank in range(PRG_BANKS):
        load(code, PRG, bank)
        report(code, 0x8000 + BANK_NUMBER)
    report(code, 0xC000 + BANK_NUMBER)
    harness = await boot(dut, code)
    expected = [BANK_TAG + bank for bank in (*range(PRG_BANKS), PRG_BANKS - 1)]
    assert await harness.run_until_results(len(expected)) == expected


@cocotb.test()
async def test_read_modify_write(dut: "DUT"):
    """INC writes twice in a row: the MMC1 takes the first, the byte it
    read. On a $FF it resets the MMC1, and on a $01 it shifts in a 1."""
    code = program()
    ones, resets = 0xD000, 0xD001
    load(code, PRG, 3)
    # Leave a load half done, and abandon it
    code.lda_imm(0).sta(PRG).sta(PRG)
    code.absolute(0xEE, resets)  # INC
    # Bits 1, 0, 1, 0, 0, whose last write picks the register
    code.absolute(0xEE, ones).lda_imm(0).sta(PRG)
    code.absolute(0xEE, ones).lda_imm(0).sta(PRG).sta(PRG)
    report(code, 0x8000 + BANK_NUMBER)
    code.label("done").jmp("done")
    while code.here < ones:
        code.emit(0)
    code.emit(0x01, 0xFF)
    harness = await boot(dut, code)
    assert await harness.run_until_results(1) == [BANK_TAG + 5]


@cocotb.test()
async def test_prg_ram(dut: "DUT"):
    """The CPU can use PRG RAM, and reads open bus while either enable is
    off: the PRG bank register's bit 4, or SNROM's CHR bank bit 4."""
    code = program()
    address = 0x7123
    open_bus = address >> 8
    code.lda_imm(0xC5).sta(address)
    report(code, address)
    for register in (PRG, CHR_0):
        load(code, register, 0x10)
        code.lda_imm(0xEE).sta(address)
        # RESULTS is in the disabled PRG RAM too, but the harness reads the bus
        report(code, address)
        load(code, register, 0)
        report(code, address)
    harness = await boot(dut, code)
    assert await harness.run_until_results(5) == [0xC5, open_bus, 0xC5, open_bus, 0xC5]


@cocotb.test()
async def test_ppu(dut: "DUT"):
    """The PPU can write and read CHR RAM, and the mirroring follows the
    MMC1."""
    code = program()
    for wait in ("vblank_1", "vblank_2"):
        code.label(wait).bit(PPUSTATUS).bpl(wait)

    def point(address: int):
        code.lda_imm(address >> 8).sta(PPUADDR).lda_imm(address & 0xFF).sta(PPUADDR)

    def write(address: int, data: int):
        point(address)
        code.lda_imm(data).sta(PPUDATA)

    def read(address: int):
        point(address)
        # The first read only fills the read buffer
        code.lda(PPUDATA)
        report(code, PPUDATA)

    write(0x0123, 0x5A)
    write(0x1123, 0xA7)
    read(0x0123)
    read(0x1123)
    load(code, CONTROL, 0b01110)  # Vertical
    write(0x2000, 0xAB)
    write(0x2400, 0xCD)
    read(0x2800)
    read(0x2C00)
    load(code, CONTROL, 0b01111)  # Horizontal
    read(0x2400)
    read(0x2800)
    for screen in (0, 1):
        load(code, CONTROL, 0b01100 | screen)
        read(0x2000)
    harness = await boot(dut, code)
    expected = [0x5A, 0xA7, 0xAB, 0xCD, 0xAB, 0xCD, 0xAB, 0xCD]
    assert await harness.run_until_results(len(expected), max_cycles=150_000) == expected
