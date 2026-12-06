"""Tests for the NROM cartridge board (`nrom`).

The board has no logic, only wiring, so these check each trace against
NESdev's description of NROM: the PRG ROM on `/ROMSEL` (mirrored on
NROM-128), the CHR ROM on PA13 and `/RD`, and the nametable RAM's `/CE` and
A10. The `GENERIC_*` variables say which board this is.
"""

import os
from typing import TYPE_CHECKING

import cocotb
from cocotb.triggers import Timer

if TYPE_CHECKING:
    from nrom import Nrom as DUT

NROM_256 = os.getenv("GENERIC_nrom_256", "true") == "true"
HORIZONTAL = os.getenv("GENERIC_horizontal_mirroring", "false") == "true"


async def settle():
    await Timer(1, unit="ns")


def idle(dut: "DUT"):
    dut.cpu_address.value = 0
    dut.n_ROMSEL.value = 1
    dut.ppu_address.value = 0x2000
    dut.n_PA13.value = 0
    dut.n_RD.value = 1
    dut.prg_rom_data.value = 0x5A
    dut.chr_rom_data.value = 0xA5


@cocotb.test()
async def test_prg_rom(dut: "DUT"):
    """The PRG ROM is on A0-A13 (and A14 on NROM-256), and drives the data
    bus exactly while /ROMSEL is low."""
    idle(dut)
    for address in (0x0000, 0x1234, 0x3FFF, 0x4000, 0x5678, 0x7FFF):
        dut.cpu_address.value = address
        await settle()
        expected = address if NROM_256 else address & 0x3FFF
        assert dut.prg_rom_address.value == expected, f"${0x8000 | address:04X} reads ROM {dut.prg_rom_address.value}"
        assert dut.cpu_data_enable.value == 0, "Drove the bus without /ROMSEL"
        assert dut.cpu_data_out.value == 0xFF, "Didn't release the bus"
        dut.n_ROMSEL.value = 0
        await settle()
        assert dut.cpu_data_enable.value == 1, "Didn't drive the bus on /ROMSEL"
        assert dut.cpu_data_out.value == 0x5A, f"Drove {dut.cpu_data_out.value}, not the ROM's byte"
        dut.n_ROMSEL.value = 1


@cocotb.test()
async def test_chr_rom(dut: "DUT"):
    """The CHR ROM is on PA0-PA12, and drives the AD bus while PA13 and /RD
    are both low."""
    idle(dut)
    for address in (0x0000, 0x0123, 0x1FFF):
        for pa13 in (0, 1):
            for n_rd in (0, 1):
                dut.ppu_address.value = address | (pa13 << 13)
                dut.n_PA13.value = 1 - pa13
                dut.n_RD.value = n_rd
                await settle()
                assert dut.chr_rom_address.value == address
                selected = not pa13 and not n_rd
                assert dut.ppu_data_enable.value == selected, f"Enable wrong at PA13={pa13}, /RD={n_rd}"
                assert dut.ppu_data_out.value == (0xA5 if selected else 0xFF)


@cocotb.test()
async def test_nametables(dut: "DUT"):
    """CIRAM /CE is /PA13, and CIRAM A10 is PA10 (vertical mirroring) or
    PA11 (horizontal)."""
    idle(dut)
    for table in range(4):
        for pa13 in (0, 1):
            dut.ppu_address.value = (pa13 << 13) | (table << 10) | 0x155
            dut.n_PA13.value = 1 - pa13
            await settle()
            assert dut.CIRAM_n_CE.value == 1 - pa13
            expected = (table >> 1) if HORIZONTAL else (table & 1)
            assert dut.CIRAM_A10.value == expected, f"Nametable {table} is CIRAM page {dut.CIRAM_A10.value}"


@cocotb.test()
async def test_no_irq(dut: "DUT"):
    """NROM never interrupts."""
    idle(dut)
    await settle()
    assert dut.n_IRQ.value == 1
