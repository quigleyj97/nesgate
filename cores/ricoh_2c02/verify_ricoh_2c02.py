"""Tests for the whole 2C02 (`ricoh_2c02`), through its pins, using
`harness.py` for the CPU's side and the cartridge's VRAM.

The expected behaviour is NESdev's ("PPU registers", "PPU frame timing",
"PPU power up state", "PPU scrolling", "PPU rendering", "NMI", "Open bus
behavior"), and frames are checked against `reference.py`, a renderer
written from those pages.
"""

import random
from typing import TYPE_CHECKING

import cocotb
from cocotb.triggers import RisingEdge

from cores.ricoh_2c02.harness import (
    OAMADDR,
    OAMDATA,
    PPUCTRL,
    PPUDATA,
    PPUMASK,
    PPUSCROLL,
    PPUSTATUS,
    PRE_RENDER_LINE,
    Ricoh2C02Harness,
)
from cores.ricoh_2c02.reference import Frame, render

if TYPE_CHECKING:
    from ricoh_2c02 import Ricoh2c02 as DUT


async def setup(dut: "DUT", mirroring: str = "vertical") -> Ricoh2C02Harness:
    ppu = Ricoh2C02Harness(dut, mirroring)
    await ppu.start()
    return ppu


async def past_reset(ppu: Ricoh2C02Harness):
    """Run to the pre-render line, after which the registers take writes."""
    await ppu.run_until(PRE_RENDER_LINE, 10)


@cocotb.test()
async def test_vblank_flag(dut: "DUT"):
    """The VBlank flag is set at dot 1 of line 241, reading $PPUSTATUS clears it,
    and the pre-render line clears it too."""
    ppu = await setup(dut)
    await ppu.run_until(240, 300)
    assert not await ppu.read(PPUSTATUS) & 0x80, "VBlank set before line 241"
    await ppu.run_until(241, 10)
    assert await ppu.read(PPUSTATUS) & 0x80, "VBlank not set on line 241"
    assert not await ppu.read(PPUSTATUS) & 0x80, "Reading $PPUSTATUS didn't clear VBlank"
    await ppu.run_until(241 + 5, 0)
    assert not await ppu.read(PPUSTATUS) & 0x80, "VBlank set again"
    # Left set through vertical blank, it's cleared on the pre-render line
    await ppu.run_until(241, 10)
    await ppu.run_until(PRE_RENDER_LINE, 20)
    assert not await ppu.read(PPUSTATUS) & 0x80, "Pre-render line didn't clear VBlank"


@cocotb.test()
async def test_writes_ignored_after_reset(dut: "DUT"):
    """Until the pre-render line after reset, writes to $PPUCTRL are ignored:
    an NMI enabled then doesn't happen. After it, it does."""
    ppu = await setup(dut)
    # Reset away from the pre-render line, wherever the last test left it
    await ppu.run_until(100, 0)
    await ppu.reset()
    await ppu.run_until(100, 0)
    await ppu.write(PPUCTRL, 0x80)
    await ppu.run_until(241, 20)
    assert not ppu.interrupt(), "/INT low though $PPUCTRL was written before the pre-render line"
    await ppu.run_until(PRE_RENDER_LINE, 20)
    await ppu.write(PPUCTRL, 0x80)
    await ppu.run_until(240, 330)
    assert not ppu.interrupt(), "/INT low before VBlank"
    await ppu.run_until(241, 20)
    assert ppu.interrupt(), "No NMI at VBlank"


@cocotb.test()
async def test_nmi(dut: "DUT"):
    """/INT goes low while the VBlank flag and $PPUCTRL bit 7 are both set:
    reading $PPUSTATUS releases it, and enabling NMIs while the flag is set pulls
    it low at once."""
    ppu = await setup(dut)
    await past_reset(ppu)
    await ppu.write(PPUCTRL, 0x80)
    await ppu.run_until(241, 20)
    assert ppu.interrupt(), "No NMI at VBlank"
    await ppu.read(PPUSTATUS)
    assert not ppu.interrupt(), "Reading $PPUSTATUS didn't release /INT"
    # Disabled, then enabled again while the flag is set
    await ppu.write(PPUCTRL, 0x00)
    await ppu.run_until(PRE_RENDER_LINE, 20)
    await ppu.run_until(241, 20)
    assert not ppu.interrupt(), "NMI while disabled"
    await ppu.write(PPUCTRL, 0x80)
    await ppu.idle()
    assert ppu.interrupt(), "Enabling NMIs during VBlank didn't interrupt"
    await ppu.write(PPUCTRL, 0x00)
    await ppu.idle()
    assert not ppu.interrupt(), "Disabling NMIs didn't release /INT"


@cocotb.test()
async def test_vram(dut: "DUT"):
    """$PPUADDR sets the address and $PPUDATA writes VRAM there, stepping by 1 or
    32 ($PPUCTRL bit 2). Reads are one behind, through the read buffer."""
    ppu = await setup(dut)
    await past_reset(ppu)
    rng = random.Random(20)
    data = [rng.randrange(256) for _ in range(40)]
    await ppu.write_vram(0x2100, data)
    assert ppu.ciram[0x100:0x100 + 40] == bytes(data), "$PPUDATA writes didn't land"
    # Writes into CHR go out on the pins too (CHR RAM on a cartridge)
    await ppu.write_vram(0x0FF0, data[:16])
    assert ppu.chr[0xFF0:0x1000] == bytes(data[:16])
    # Reads: the first returns the buffer's stale byte
    values = await ppu.read_vram(0x2100, 11)
    assert values[1:] == data[:10], f"$PPUDATA reads {values[1:]}"
    # Stepping by 32
    await ppu.write(PPUCTRL, 0x04)
    await ppu.write_vram(0x2400, data[:8])
    assert [ppu.ciram[0x400 + 32 * n] for n in range(8)] == data[:8], "Didn't step by 32"
    values = await ppu.read_vram(0x2400, 9)
    assert values[1:] == data[:8]


@cocotb.test()
async def test_palette(dut: "DUT"):
    """Palette reads aren't buffered, bits 6-7 are open bus, $3F10/$3F14/
    $3F18/$3F1C mirror $3F00/$3F04/$3F08/$3F0C, and the palette repeats every
    32 bytes. A palette read loads the buffer with the nametable byte under
    it."""
    ppu = await setup(dut)
    await past_reset(ppu)
    rng = random.Random(21)
    palette = [rng.randrange(64) for _ in range(32)]
    await ppu.write_vram(0x3F00, palette)
    expected = list(palette)
    for mirror in (0x10, 0x14, 0x18, 0x1C):
        expected[mirror & 0x0F] = palette[mirror]
        expected[mirror] = palette[mirror]
    values = await ppu.read_vram(0x3F00, 32)
    assert [v & 0x3F for v in values] == expected, "Palette read back wrong"
    values = await ppu.read_vram(0x3FE0, 32)
    assert [v & 0x3F for v in values] == expected, "Palette doesn't repeat"
    # The nametable under the palette goes into the buffer
    ppu.ciram[ppu._ciram_index(0x3F05)] = 0xA5
    await ppu.read_vram(0x3F05, 1)
    await ppu.set_address(0x2000)
    assert await ppu.read(PPUDATA) == 0xA5, "Palette read didn't buffer the nametable"


@cocotb.test()
async def test_oam(dut: "DUT"):
    """$OAMADDR/$OAMDATA write OAM, stepping OAMADDR; reads don't step it.
    Attribute bits 2-4 read as 0."""
    ppu = await setup(dut)
    await past_reset(ppu)
    rng = random.Random(22)
    oam = [rng.randrange(256) for _ in range(256)]
    await ppu.write_oam(0, oam)
    for address in rng.sample(range(256), 40):
        await ppu.write(OAMADDR, address)
        want = oam[address] & 0xE3 if address % 4 == 2 else oam[address]
        assert await ppu.read(OAMDATA) == want, f"OAM[{address:#04x}]"
        assert await ppu.read(OAMDATA) == want, "A $OAMDATA read stepped OAMADDR"


@cocotb.test()
async def test_open_bus(dut: "DUT"):
    """Reading a write-only register returns the last value on the PPU's
    data bus, and $PPUSTATUS's low 5 bits are open bus too."""
    ppu = await setup(dut)
    await past_reset(ppu)
    await ppu.write(PPUMASK, 0x00)
    for value in (0x5A, 0xC3, 0x1F):
        await ppu.write(OAMADDR, value)
        assert await ppu.read(PPUCTRL) == value, f"$PPUCTRL read after writing {value:#04x}"
        assert await ppu.read(PPUSTATUS) & 0x1F == value & 0x1F, "$PPUSTATUS low bits"


# region Frames

#: The colour of pixel x of a line comes out while the H counter is at
#: x + 4 (measured: the background takes two dots to reach the multiplexer,
#: and the multiplexer, palette and video generator latch it on the way)
PIXEL_LATENCY = 4


async def capture_frame(ppu: Ricoh2C02Harness) -> list[list[int]]:
    """Record `pixel_color` for every pixel of the next frame, from line 0.
    Each is sampled as PCLK rises, so it's the value from the end of the dot
    the counters still show."""
    dut = ppu.dut
    pixels = [[-1] * 256 for _ in range(240)]
    await ppu.run_until(PRE_RENDER_LINE, 300)
    while True:
        await RisingEdge(dut.pclk)
        line, dot = ppu.scanline(), ppu.dot()
        if line < 240 and PIXEL_LATENCY <= dot < 256 + PIXEL_LATENCY:
            pixels[line][dot - PIXEL_LATENCY] = int(dut.pixel_color.value)
        if line == 240:
            return pixels


def palette_ram(palette: list[int]) -> bytes:
    """What the palette RAM holds after `palette` is written to $3F00-$3F1F:
    the writes to $3F10/$3F14/$3F18/$3F1C land on $3F00/$3F04/$3F08/$3F0C."""
    ram = list(palette)
    for mirror in (0x10, 0x14, 0x18, 0x1C):
        ram[mirror & 0x0F] = palette[mirror]
    return bytes(ram)


async def render_frame(
    ppu: Ricoh2C02Harness,
    rng: random.Random,
    ctrl: int,
    mask: int,
    scroll: tuple[int, int],
    oam: list[int],
) -> tuple[Frame, list[list[int]], int]:
    """Fill VRAM, the palette and OAM, set the registers in vertical blank,
    and record the next frame. Returns the reference's frame, the PPU's, and
    $PPUSTATUS once the frame is drawn."""
    await past_reset(ppu)
    ppu.chr[:] = bytes(rng.randrange(256) for _ in range(len(ppu.chr)))
    ppu.ciram[:] = bytes(rng.randrange(256) for _ in range(len(ppu.ciram)))
    palette = [rng.randrange(64) for _ in range(32)]
    await ppu.write(PPUCTRL, 0x00)
    await ppu.write_vram(0x3F00, palette)
    await ppu.write_oam(0, oam)
    await ppu.run_until(241, 10)
    await ppu.read(PPUSTATUS)
    await ppu.write(PPUCTRL, ctrl)
    await ppu.write(PPUSCROLL, scroll[0])
    await ppu.write(PPUSCROLL, scroll[1])
    await ppu.write(PPUMASK, mask)
    pixels = await capture_frame(ppu)
    status = await ppu.read(PPUSTATUS)
    await ppu.write(PPUMASK, 0x00)

    x, y = scroll
    t = (ctrl & 3) << 10 | (y >> 3) << 5 | x >> 3 | (y & 7) << 12
    stored_oam = bytes(b & 0xE3 if n % 4 == 2 else b for n, b in enumerate(oam))
    reference = render(ppu.peek, palette_ram(palette), stored_oam, ctrl, mask, t, x & 7)
    return reference, pixels, status


def check_frame(reference: Frame, pixels: list[list[int]]):
    wrong = [
        (x, y, pixels[y][x], reference.pixels[y][x])
        for y in range(240) for x in range(256)
        if pixels[y][x] != reference.pixels[y][x]
    ]
    assert not wrong, (
        f"{len(wrong)} pixels wrong, first: "
        + ", ".join(f"({x},{y}) {got:#04x} != {want:#04x}" for x, y, got, want in wrong[:8])
    )


def random_sprites(rng: random.Random, tall: bool = False) -> list[int]:
    """64 sprites, at most 8 on any line, anywhere on the screen."""
    height = 16 if tall else 8
    oam: list[int] = []
    lines = [0] * 256
    for _ in range(64):
        y = rng.randrange(240)
        if max(lines[y + 1:y + 1 + height], default=0) >= 8:
            y = 0xF0
        else:
            for line in range(y + 1, min(y + 1 + height, 256)):
                lines[line] += 1
        oam += [y, rng.randrange(256), rng.randrange(256), rng.randrange(256)]
    return oam


@cocotb.test()
async def test_frame_background(dut: "DUT"):
    """A scrolled background, every pixel as NESdev's rendering rules say."""
    ppu = await setup(dut)
    rng = random.Random(30)
    oam = [0xF0] * 256
    reference, pixels, _ = await render_frame(ppu, rng, 0x11, 0x0A, (77, 133), oam)
    check_frame(reference, pixels)


@cocotb.test()
async def test_frame_sprites(dut: "DUT"):
    """Sprites over a background, both pattern tables, horizontal mirroring
    and a scroll into the next nametable down."""
    ppu = await setup(dut, mirroring="horizontal")
    rng = random.Random(31)
    reference, pixels, status = await render_frame(
        ppu, rng, 0x0A, 0x1E, (3, 201), random_sprites(rng)
    )
    check_frame(reference, pixels)
    assert bool(status & 0x40) == (reference.sprite0_hit is not None), (
        f"Sprite 0 hit flag {status & 0x40:#04x}, reference hit at {reference.sprite0_hit}"
    )


@cocotb.test()
async def test_frame_clipping(dut: "DUT"):
    """$PPUMASK bits 1 and 2 clear: neither the background nor sprites show in
    the left 8 pixels."""
    ppu = await setup(dut)
    rng = random.Random(32)
    oam = random_sprites(rng)
    # Some sprites in the left 8 pixels
    for n in range(0, 64, 4):
        oam[4 * n + 3] = rng.randrange(8)
    reference, pixels, _ = await render_frame(ppu, rng, 0x10, 0x18, (250, 7), oam)
    check_frame(reference, pixels)


@cocotb.test()
async def test_frame_tall_sprites(dut: "DUT"):
    """8x16 sprites, which take their pattern table from the tile number."""
    ppu = await setup(dut)
    rng = random.Random(33)
    reference, pixels, _ = await render_frame(
        ppu, rng, 0x20, 0x1E, (128, 64), random_sprites(rng, tall=True)
    )
    check_frame(reference, pixels)

# endregion


# region Flags

async def opaque_background(ppu: Ricoh2C02Harness, oam: list[int]):
    """An opaque background everywhere (tile 0, colour 1), tile 1 an opaque
    sprite, `oam` in OAM, and rendering on from the next frame."""
    await past_reset(ppu)
    ppu.chr[:] = bytes(0x2000)
    ppu.chr[0x00:0x08] = bytes([0xFF] * 8)
    ppu.chr[0x10:0x18] = bytes([0xFF] * 8)
    ppu.ciram[:] = bytes(len(ppu.ciram))
    await ppu.write(PPUCTRL, 0x00)
    await ppu.write_vram(0x3F00, [0x0F, 0x30, 0x16, 0x27] * 8)
    await ppu.write_oam(0, oam)
    await ppu.run_until(241, 10)
    await ppu.write(PPUSCROLL, 0)
    await ppu.write(PPUSCROLL, 0)
    await ppu.write(PPUMASK, 0x1E)
    await ppu.run_until(PRE_RENDER_LINE, 300)


@cocotb.test()
async def test_sprite_zero_hit(dut: "DUT"):
    """Sprite 0 hit is set when the first opaque pixel of sprite 0 is drawn
    over an opaque background, stays set, and the pre-render line clears
    it."""
    ppu = await setup(dut)
    # Sprite 0 on lines 50-57, from x = 100
    await opaque_background(ppu, [49, 0x01, 0x00, 100] + [0xF0] * 252)
    await ppu.run_until(49, 200)
    assert not await ppu.read(PPUSTATUS) & 0x40, "Hit before sprite 0's line"
    await ppu.run_until(50, 60)
    assert not await ppu.read(PPUSTATUS) & 0x40, "Hit before sprite 0's first pixel"
    await ppu.run_until(50, 150)
    assert await ppu.read(PPUSTATUS) & 0x40, "No hit after sprite 0's first pixel"
    await ppu.run_until(200, 0)
    assert await ppu.read(PPUSTATUS) & 0x40, "The hit flag didn't stay set"
    await ppu.run_until(PRE_RENDER_LINE, 20)
    assert not await ppu.read(PPUSTATUS) & 0x40, "The pre-render line didn't clear the flag"


@cocotb.test()
async def test_sprite_zero_hit_x255(dut: "DUT"):
    """Sprite 0 can't hit at x = 255."""
    ppu = await setup(dut)
    await opaque_background(ppu, [49, 0x01, 0x00, 255] + [0xF0] * 252)
    await ppu.run_until(100, 0)
    assert not await ppu.read(PPUSTATUS) & 0x40, "Hit at x = 255"


@cocotb.test()
async def test_sprite_overflow(dut: "DUT"):
    """The overflow flag is set when more than 8 sprites are on a line, and
    not for 8."""
    for count in (8, 9):
        ppu = await setup(dut)
        # `count` sprites on lines 100-107; their other bytes are off the
        # line, so the search for a ninth doesn't go wrong
        oam = [99, 0xFF, 0xFF, 0xFF] * count + [0xF0] * (256 - 4 * count)
        await opaque_background(ppu, oam)
        await ppu.run_until(99, 0)
        assert not await ppu.read(PPUSTATUS) & 0x20, f"{count} sprites: overflow too early"
        await ppu.run_until(110, 0)
        overflow = bool(await ppu.read(PPUSTATUS) & 0x20)
        assert overflow == (count > 8), f"{count} sprites: overflow flag {overflow}"

# endregion
