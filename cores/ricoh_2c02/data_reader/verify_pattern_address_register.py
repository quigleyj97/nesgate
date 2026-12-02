"""Tests for the pattern address register (`pattern_address_register`).

The pattern fetches on dots 5-8 of every 8 read a tile's row: the low byte
at `table | tile << 4 | row`, then the high byte 8 above (NESdev, PPU pattern
tables). For the background, the table is `$PPUCTRL` bit 4, the tile the name
table byte fetched on dot 2, and the row fine Y. For sprites, during the
sprite fetches (dots 257-320), the tile byte comes from the OAM buffer, and
the row is the sprite's (the line minus its Y), flipped by attribute bit 7.
8x8 sprites use `$PPUCTRL` bit 3 for the table; 8x16 sprites use bit 0 of the
tile byte, and the row's bit 3 picks the top or bottom tile, which a
vertical flip swaps (NESdev, PPU OAM).

The testbench checks the address on the PCLK of dots 5 and 7, where the
address multiplexer latches it for the ALE of the low and high fetches.
"""

import random
from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.data_reader.fetch_timing import FetchDriver
from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from pattern_address_register import PatternAddressRegister as DUT

PORTS = {
    "H0_DD": "h0_delayed_H0_DD",
    "F_NT": "fetch_name_table_F_NT",
    "OBJ_READ": "object_read_OBJ_READ",
    "H1_D": "h1_delayed_H1_D",
}


async def setup(dut: "DUT") -> FetchDriver:
    clock = PixelClock(dut)
    for name in ("background_table_BGSEL", "sprite_table_OBSEL", "sprite_size_O_8_16",
                 "object_read_attribute_OBJ_RD_ATTR"):
        getattr(dut, name).value = 0
    dut.sprite_row_OV.value = 0
    dut.fine_v_FVO.value = 0
    dut.bus_OB_in.value = 0
    dut.bus_PD_in.value = 0
    await clock.start()
    return FetchDriver(dut, clock, PORTS)


async def fetch(driver: FetchDriver, name: int = 0, tile: int = 0, attributes: int = 0) -> list[int]:
    """Run one 8-dot fetch, from dot 1 to dot 8, as VRAM and the OAM buffer
    would answer it: the name table byte on PD during dot 2, the sprite's
    tile byte on OB during dots 1-3, and its attribute byte during dot 4,
    with OBJ_RD_ATTR. Returns the address during the PCLK of dots 5 and 7."""
    dut = driver.dut
    seen: list[int] = []

    def monitor(phase: str, _: int):
        if phase == "pclk" and driver.h % 8 in (5, 7):
            seen.append(int(dut.pattern_address_PAT_ADR.value))

    driver.clock.monitors.append(monitor)
    for dot in range(1, 9):
        assert driver.h % 8 == dot % 8
        dut.bus_PD_in.value = name if dot == 2 else 0xEE
        dut.bus_OB_in.value = tile if dot <= 3 else attributes if dot == 4 else 0xEE
        attribute_read = {"object_read_attribute_OBJ_RD_ATTR": 1} if dot == 4 else None
        await driver.dot(pclk=attribute_read)
    driver.clock.monitors.remove(monitor)
    return seen


@cocotb.test()
async def test_background(dut: "DUT"):
    """Background fetches address the name table's tile in the `$PPUCTRL` bit 4
    table, at the fine Y row."""
    driver = await setup(dut)
    random.seed(4)
    await driver.run_to(1)
    for group in range(32):
        name, fine_y, table = random.randrange(256), random.randrange(8), group % 2
        dut.fine_v_FVO.value = fine_y
        dut.background_table_BGSEL.value = table
        dut.sprite_table_OBSEL.value = 1 - table
        low = table << 12 | name << 4 | fine_y
        assert await fetch(driver, name=name) == [low, low | 8], f"Tile {name:02X}, row {fine_y}"


async def sprites(driver: FetchDriver, size_8x16: bool, table: int):
    dut = driver.dut
    dut.sprite_size_O_8_16.value = int(size_8x16)
    dut.sprite_table_OBSEL.value = table
    dut.background_table_BGSEL.value = 1 - table
    await driver.run_to(257)
    for _ in range(8):
        tile, row, flip = random.randrange(256), random.randrange(16 if size_8x16 else 8), random.randrange(2)
        dut.sprite_row_OV.value = row
        flipped = row ^ (15 if size_8x16 else 7) if flip else row
        if size_8x16:
            low = (tile & 1) << 12 | (tile & 0xFE) << 4 | (flipped & 8) << 1 | flipped & 7
        else:
            low = table << 12 | tile << 4 | flipped
        seen = await fetch(driver, name=0x55, tile=tile, attributes=flip << 7 | random.randrange(128))
        assert seen == [low, low | 8], (
            f"Tile {tile:02X}, row {row}, flip {flip}: {[f'{a:04X}' for a in seen]}, expected {low:04X}"
        )


@cocotb.test()
async def test_8x8_sprites(dut: "DUT"):
    """8x8 sprite fetches address the OAM tile in the `$PPUCTRL` bit 3 table, at
    the sprite's row, flipped by attribute bit 7."""
    driver = await setup(dut)
    random.seed(8)
    for table in (0, 1):
        await sprites(driver, False, table)


@cocotb.test()
async def test_8x16_sprites(dut: "DUT"):
    """8x16 sprite fetches take the table from bit 0 of the tile byte, and the
    top or bottom tile from the row, all flipped by attribute bit 7."""
    driver = await setup(dut)
    random.seed(16)
    for table in (0, 1):
        await sprites(driver, True, table)
