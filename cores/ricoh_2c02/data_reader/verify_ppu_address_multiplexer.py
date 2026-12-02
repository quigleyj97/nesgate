"""Tests for the PPU address multiplexer (`ppu_address_multiplexer`).

While rendering, each 8-dot fetch puts out the name table address, then the
attribute address, then the pattern address twice (NESdev, PPU rendering).
While blanking the address is `v` (the name table address), except that a
`$PPUDATA` write's data goes out on the low byte.
"""

from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.data_reader.fetch_timing import FetchDriver
from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from ppu_address_multiplexer import PpuAddressMultiplexer as DUT

PORTS = {"H2_D": "h2_delayed_H2_D", "F_AT": "fetch_attribute_F_AT", "BLNK": "blank_BLNK"}
NT, AT, PAT, DB = 0x2ABC, 0x23F5, 0x1A5B, 0xC3


async def setup(dut: "DUT") -> FetchDriver:
    clock = PixelClock(dut)
    dut.data_to_address_DB_PAR.value = 0
    dut.name_table_address_NT_ADR.value = NT
    dut.attribute_address_AT_ADR.value = AT
    dut.pattern_address_PAT_ADR.value = PAT
    dut.bus_DB_in.value = DB
    await clock.start()
    return FetchDriver(dut, clock, PORTS)


@cocotb.test()
async def test_rendering(dut: "DUT"):
    """While rendering, the address during the ALE dots 1, 3, 5 and 7 of every
    8 is the name table, attribute, then pattern address, and holds through
    the data dot after each."""
    driver = await setup(dut)
    await driver.run_to(0)
    expected = {1: NT, 2: NT, 3: AT, 4: AT, 5: PAT, 6: PAT, 7: PAT, 0: PAT}
    for dot in range(64):
        await driver.dot()
        assert dut.address_PA.value == expected[dot % 8], f"Dot {dot}: {int(dut.address_PA.value):04X}"


@cocotb.test()
async def test_blanking(dut: "DUT"):
    """While blanking, the address is `v`, and DB/PAR puts the data bus out
    on the low byte, from the PCLK after it rises. (The VRAM controller holds
    DB/PAR from one `/PCLK` to the next.)"""
    driver = await setup(dut)
    driver.rendering = False
    await driver.run_to(0)
    for _ in range(16):
        await driver.dot()
        assert dut.address_PA.value == NT
    await driver.dot(n_pclk={"data_to_address_DB_PAR": 1})
    assert dut.address_PA.value == NT, "Changed before PCLK"
    await driver.dot(pclk={"data_to_address_DB_PAR": 1})
    assert dut.address_PA.value == (NT & 0x3F00) | DB, "Data not out on the low byte"
    await driver.dot()
    assert dut.address_PA.value == NT
