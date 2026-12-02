"""Tests for the palette (`color_ram`).

NESdev's palette rules: 32 entries of 6 bits at `$3F00`-`$3F1F`, where
`$3F10`, `$3F14`, `$3F18` and `$3F1C` are the same entries as `$3F00`,
`$3F04`, `$3F08` and `$3F0C`. A `$PPUDATA` read of the palette returns the entry
in bits 0-5, with open bus in bits 6-7, after greyscale has cleared bits 0-3,
and greyscale doesn't change what's stored. Greyscale ANDs every colour shown
with `$30`.

Here the palette address is driven directly, as the picture multiplexer would
during the CPU's access (the VRAM address's low five bits). A `$PPUDATA` write
ends with `DB_PAR` during a PCLK, while the internal data bus still holds the
value written.
"""

import random
from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from color_ram import ColorRam as DUT


def entry(address: int) -> int:
    """The entry an address is: `$3F1x` with bits 0-1 clear is `$3F0x`."""
    return address & 0x0F if address & 0x03 == 0 else address


async def setup(dut: "DUT") -> PixelClock:
    clock = PixelClock(dut)
    dut.palette_address_PAL.value = 0
    dut.read_R7.value = 0
    dut.direct_color_TH_MUX.value = 0
    dut.data_out_DB_PAR.value = 0
    dut.picture_PICTURE.value = 1
    dut.greyscale_BnW.value = 0
    dut.bus_DB_in.value = 0
    await clock.start()
    await clock.run(2)
    return clock


async def write(dut: "DUT", clock: PixelClock, address: int, value: int):
    """Write `$3F00 + address` through `$PPUDATA`."""
    dut.direct_color_TH_MUX.value = 1
    dut.palette_address_PAL.value = address
    dut.bus_DB_in.value = value
    await clock.dot(pclk={"data_out_DB_PAR": 1})
    await clock.dot()
    dut.direct_color_TH_MUX.value = 0


async def read(dut: "DUT", clock: PixelClock, address: int) -> int:
    """Read `$3F00 + address` through `$PPUDATA`."""
    dut.direct_color_TH_MUX.value = 1
    dut.palette_address_PAL.value = address
    dut.read_R7.value = 1
    await clock.run(2)
    value = int(dut.bus_DB_out.value)
    dut.read_R7.value = 0
    dut.direct_color_TH_MUX.value = 0
    assert value >> 6 == 3, f"Drove bits 6-7: ${value:02X}"
    return value & 0x3F


@cocotb.test()
async def test_write_and_read(dut: "DUT"):
    """Every address reads back the last value written to its entry, in 6
    bits, mirrors included."""
    clock = await setup(dut)
    rng = random.Random(7)
    stored: dict[int, int] = {}
    for address in rng.sample(range(32), 32) + rng.sample(range(32), 16):
        value = rng.randrange(256)
        await write(dut, clock, address, value)
        stored[entry(address)] = value & 0x3F
    for address in range(32):
        value = await read(dut, clock, address)
        assert value == stored[entry(address)], f"${0x3F00 + address:04X} read ${value:02X}"


@cocotb.test()
async def test_read_in_vblank(dut: "DUT"):
    """Outside the picture (during vertical blank, say), reads still return
    the whole colour, hue included."""
    clock = await setup(dut)
    dut.picture_PICTURE.value = 0
    await write(dut, clock, 0x07, 0x1B)
    assert await read(dut, clock, 0x07) == 0x1B


@cocotb.test()
async def test_mirrors(dut: "DUT"):
    """`$3F10`/`$3F14`/`$3F18`/`$3F1C` share their entries with
    `$3F00`/`$3F04`/`$3F08`/`$3F0C`, both ways, and the other sprite entries
    don't."""
    clock = await setup(dut)
    for low in (0x00, 0x04, 0x08, 0x0C):
        await write(dut, clock, low | 0x10, 0x11 + low)
        assert await read(dut, clock, low) == 0x11 + low, f"${0x3F10 + low:04X} isn't mirrored"
        await write(dut, clock, low, 0x22 + low)
        assert await read(dut, clock, low | 0x10) == 0x22 + low, f"${0x3F00 + low:04X} isn't mirrored"
    for low in (0x01, 0x05, 0x0A, 0x0F):
        await write(dut, clock, low, 0x01)
        await write(dut, clock, low | 0x10, 0x02)
        assert await read(dut, clock, low) == 0x01, f"${0x3F10 + low:04X} overwrote ${0x3F00 + low:04X}"


@cocotb.test()
async def test_cpu_access_only_in_palette(dut: "DUT"):
    """Outside the palette, `$PPUDATA` reads don't drive the bus, and writes
    don't change the palette."""
    clock = await setup(dut)
    await write(dut, clock, 0x05, 0x00)
    dut.palette_address_PAL.value = 0x05
    dut.bus_DB_in.value = 0x2C
    await clock.dot(pclk={"data_out_DB_PAR": 1})
    dut.read_R7.value = 1
    await clock.run(2)
    assert dut.bus_DB_out.value == 0xFF, "Drove the bus outside the palette"
    dut.read_R7.value = 0
    assert await read(dut, clock, 0x05) == 0x00, "Wrote the palette from outside it"


@cocotb.test()
async def test_greyscale(dut: "DUT"):
    """Greyscale ANDs the colour shown, and the colour read, with `$30`, but
    leaves the entry alone."""
    clock = await setup(dut)
    await write(dut, clock, 0x03, 0x2A)
    dut.greyscale_BnW.value = 1
    assert await read(dut, clock, 0x03) == 0x20, "Read wasn't greyscale"
    dut.palette_address_PAL.value = 0x03
    await clock.run(3)
    assert dut.chroma_CC.value == 0 and dut.luma_LL.value == 2, "Colour wasn't greyscale"
    dut.greyscale_BnW.value = 0
    assert await read(dut, clock, 0x03) == 0x2A, "Greyscale changed the entry"
    dut.palette_address_PAL.value = 0x03
    await clock.run(3)
    assert dut.chroma_CC.value == 0xA and dut.luma_LL.value == 2


async def stream(dut: "DUT", clock: PixelClock, addresses: list[int]) -> list[int]:
    """Look up one address a dot, as the picture multiplexer presents them,
    and return the colour coming out at the end of each dot: the chroma
    with the luma from the dot after."""
    chroma: list[int] = []
    luma: list[int] = []

    def record(phase: str, _: int):
        if phase == "n_pclk":
            chroma.append(int(dut.chroma_CC.value))
            luma.append(int(dut.luma_LL.value))

    clock.monitors.append(record)
    for address in addresses + [0]:
        dut.palette_address_PAL.value = address
        await clock.dot()
    clock.monitors.remove(record)
    return [(luma[i + 1] << 4) | chroma[i] for i in range(len(addresses))]


@cocotb.test()
async def test_lookup(dut: "DUT"):
    """Each dot's palette address comes out as its colour: its chroma at the
    end of the dot, and its luma, which goes through two more latches, at
    the end of the next one."""
    clock = await setup(dut)
    rng = random.Random(3)
    stored: dict[int, int] = {}
    for address in range(32):
        stored[entry(address)] = rng.randrange(64)
        await write(dut, clock, address, stored[entry(address)])
    addresses = [rng.randrange(32) for _ in range(200)]
    shown = await stream(dut, clock, addresses)
    for address, color in zip(addresses, shown, strict=True):
        assert color == stored[entry(address)], f"${0x3F00 + address:04X} showed ${color:02X}"


@cocotb.test()
async def test_blanking(dut: "DUT"):
    """Outside the picture, the colour buffer only passes the luma."""
    clock = await setup(dut)
    await write(dut, clock, 0x00, 0x16)
    dut.picture_PICTURE.value = 0
    assert await stream(dut, clock, [0x00] * 4) == [0x10] * 4
    dut.picture_PICTURE.value = 1
    assert await stream(dut, clock, [0x00] * 4) == [0x16] * 4
