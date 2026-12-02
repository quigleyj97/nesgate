"""Tests for the OAM, its buffer and `$OAMDATA` (`oam`).

The expected behaviour is NESdev's ("PPU OAM", "PPU registers" on OAMDATA,
"PPU sprite evaluation"):

- In vertical blank, a `$OAMDATA` write stores the byte at the OAM address, and
  a `$OAMDATA` read returns the byte there. Bits 2-4 of each sprite's attribute
  byte don't exist, and read as 0.
- Each write is carried out once, so OAMADDR steps once (`OFETCH`, which the
  sprite evaluation counts).
- While the temp OAM is being cleared (dots 1-64), the bus reads $FF, so
  `$OAMDATA` reads return $FF and the copies store $FF.
- During evaluation, a byte read from the main OAM on one dot is written to
  the temp OAM on the next, unless the temp OAM is full or evaluation has
  stopped.
- While rendering, `$OAMDATA` writes don't store the CPU's byte.

The OAM address comes from the sprite evaluation, so here the test sets it.
"""

import random
from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.sprites.sprite_timing import PRE_RENDER_LINE, Ppu

if TYPE_CHECKING:
    from oam import Oam as DUT

#: Attribute bits 2-4 don't exist
ATTRIBUTE_MASK = 0xE3


def stored(address: int, value: int) -> int:
    return value & ATTRIBUTE_MASK if address % 4 == 2 else value


async def setup(dut: "DUT") -> Ppu:
    ppu = Ppu(dut)
    dut.oam_address_OAM.value = 0
    dut.temp_oam_OAM8.value = 0
    dut.sprite_overflow_SPR_OV.value = 0
    dut.temp_full_OAMCTR2.value = 0
    await ppu.start()
    ppu.line, ppu.h = 241, 0
    await ppu.dots(4)
    return ppu


async def write(ppu: Ppu, address: int, value: int, temp: bool = False):
    ppu.dut.oam_address_OAM.value = address
    ppu.dut.temp_oam_OAM8.value = int(temp)
    await ppu.write("write_W4", value)


async def read(ppu: Ppu, address: int, temp: bool = False) -> int:
    ppu.dut.oam_address_OAM.value = address
    ppu.dut.temp_oam_OAM8.value = int(temp)
    await ppu.dots(2)
    return await ppu.read("read_R4")


@cocotb.test()
async def test_write_read(dut: "DUT"):
    """In vertical blank, every byte written reads back, with the attribute
    bytes' bits 2-4 clear."""
    ppu = await setup(dut)
    rng = random.Random(7)
    oam = [rng.randrange(256) for _ in range(256)]
    for address, value in enumerate(oam):
        await write(ppu, address, value)
    for address in range(256):
        value = await read(ppu, address)
        assert value == stored(address, oam[address]), f"OAM[{address:#04x}] read {value:#04x}"
    # The bus is released without a read
    await ppu.dots(2)
    assert dut.bus_DB_out.value == 0xFF


@cocotb.test()
async def test_one_fetch_per_write(dut: "DUT"):
    """Each `$OAMDATA` write carries out exactly one OAM write, so OAMADDR is
    stepped once."""
    ppu = await setup(dut)
    pulses: list[int] = []
    ppu.clock.monitors.append(
        lambda phase, dot: pulses.append(dot) if phase == "pclk" and dut.oam_fetch_OFETCH.value else None
    )
    for count in range(1, 6):
        await write(ppu, 0x10, count)
        await ppu.dots(6)
        assert len(pulses) == count, f"{len(pulses)} OAM writes after {count} $OAMDATA writes"


@cocotb.test()
async def test_reads_during_clear(dut: "DUT"):
    """While the temp OAM is being cleared (dots 1-64 of a rendered line),
    `$OAMDATA` reads $FF, whatever the address."""
    ppu = await setup(dut)
    for address in range(0, 256, 17):
        await write(ppu, address, 0x00)
    ppu.line, ppu.h = 20, 4
    for address in range(0, 256, 17):
        dut.oam_address_OAM.value = address
        assert await ppu.read("read_R4") == 0xFF, f"Address {address:#04x}"
        if ppu.h > 56:
            break


def copier(ppu: Ppu, pairs: list[tuple[int, int]], first_dot: int):
    """A driver that, from `first_dot`, reads main OAM address `source` on a
    dot with H0'' low and addresses temp OAM row `target` on the next, for
    each (source, target) in `pairs`, as evaluation does."""
    def drive(line: int, h: int) -> dict[str, int]:
        step = h - first_dot
        index = step // 2
        if step < 0 or index >= len(pairs):
            return {}
        source, target = pairs[index]
        if step % 2 == 0:
            return {"oam_address_OAM": source, "temp_oam_OAM8": 0}
        return {"oam_address_OAM": target << 3, "temp_oam_OAM8": 1}
    return drive


#: Dots 1-64 address each temp OAM row in turn, which the clear sets to $FF
CLEAR = [(0, n) for n in range(32)]


async def read_temp(ppu: Ppu) -> list[int]:
    """The temp OAM's 32 bytes, read in vertical blank through OB."""
    ppu.line, ppu.h = 241, 0
    values = []
    for row in range(32):
        ppu.dut.oam_address_OAM.value = row << 3
        ppu.dut.temp_oam_OAM8.value = 1
        await ppu.dots(2)
        values.append(int(ppu.dut.object_bus_OB.value))
    ppu.dut.temp_oam_OAM8.value = 0
    return values


@cocotb.test()
async def test_copy_to_temp(dut: "DUT"):
    """During evaluation, the byte read from the main OAM is copied to the
    temp OAM on the next dot; the dots 1-64 clear stores $FF."""
    ppu = await setup(dut)
    rng = random.Random(8)
    oam = [rng.randrange(256) for _ in range(256)]
    for address, value in enumerate(oam):
        await write(ppu, address, value)
    # Dots 1-64 clear the temp OAM, then evaluation copies from dot 65.
    # H0'' is the previous dot's H0, so it's low on odd dots
    sources = rng.sample(range(256), 32)
    ppu.drive.append(copier(ppu, CLEAR, 1))
    ppu.drive.append(copier(ppu, list(zip(sources, range(32))), 65))
    ppu.line, ppu.h = 50, 0
    await ppu.run_to(51)
    ppu.drive.clear()
    temp = await read_temp(ppu)
    want = [stored(source, oam[source]) for source in sources]
    assert temp == want, f"temp OAM {[hex(b) for b in temp]}, expected {[hex(b) for b in want]}"


@cocotb.test()
async def test_no_copy_when_full_or_stopped(dut: "DUT"):
    """While the temp OAM is full (OAMCTR2) or evaluation has stopped
    (SPR_OV), the copies don't write it."""
    ppu = await setup(dut)
    for address in range(32):
        await write(ppu, address, 0x40 + address)
    for flag in ("temp_full_OAMCTR2", "sprite_overflow_SPR_OV"):
        # Fill the temp OAM with the first 32 bytes
        ppu.drive.append(copier(ppu, CLEAR, 1))
        ppu.drive.append(copier(ppu, [(n, n) for n in range(32)], 65))
        ppu.line, ppu.h = 60, 0
        await ppu.run_to(61)
        ppu.drive.clear()
        filled = [stored(n, 0x40 + n) for n in range(32)]
        assert await read_temp(ppu) == filled, "Didn't fill the temp OAM"
        # The next line clears it to $FF on dots 1-64, then the copies of
        # the bytes in reverse don't land
        ppu.line, ppu.h = 60, 0
        ppu.drive.append(copier(ppu, CLEAR, 1))
        ppu.drive.append(copier(ppu, [(31 - n, n) for n in range(32)], 65))
        ppu.drive.append(lambda line, h, flag=flag: {flag: int(h >= 65)})
        await ppu.run_to(61)
        ppu.drive.clear()
        getattr(dut, flag).value = 0
        assert await read_temp(ppu) == [0xFF] * 32, f"Copied while {flag}"


@cocotb.test()
async def test_write_while_rendering(dut: "DUT"):
    """A `$OAMDATA` write while rendering doesn't store the CPU's byte."""
    ppu = await setup(dut)
    await write(ppu, 0x21, 0x5A)
    # The pre-render line, after the sprite fetches' window
    ppu.line, ppu.h = PRE_RENDER_LINE, 330
    dut.oam_address_OAM.value = 0x21
    await ppu.write("write_W4", 0xC3)
    ppu.line, ppu.h = 241, 0
    assert await read(ppu, 0x21) == 0x5A
