"""Tests for the sprite logic (`sprite_unit`): the OAM, sprite evaluation and
the object FIFO together, driven by the timing generator's outputs (see
`sprite_timing.py`).

The expected values come from NESdev's descriptions, not the gates:

- `$OAMADDR`/`$OAMDATA`: writes store a byte and increment OAMADDR, reads don't;
  attribute bits 2-4 read as 0; reads during the temp OAM clear return $FF;
  OAMADDR is 0 after the sprite fetches.
- Sprite evaluation (NESdev "PPU sprite evaluation"), modeled step by step by
  `evaluate()`, including the sprite overflow bug's diagonal search, and the
  temp OAM's contents as read during the sprite fetches: the in-range
  sprites, then sprite 63's Y position, then $FF.
- Sprite rendering (NESdev "PPU OAM", "PPU sprite priority"): each sprite's
  8 pixels from its X position, flipped or not, the lowest sprite in OAM
  winning whether it's in front of the background or not.
"""

import random
from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.sprites.sprite_timing import PRE_RENDER_LINE, Ppu

if TYPE_CHECKING:
    from sprite_unit import SpriteUnit as DUT

#: Attribute bits 2-4 don't exist
ATTRIBUTE_MASK = 0xE3


def stored(oam: list[int]) -> list[int]:
    """OAM as it reads back."""
    return [b & ATTRIBUTE_MASK if i % 4 == 2 else b for i, b in enumerate(oam)]


def evaluate(oam: list[int], line: int, tall: bool = False) -> tuple[list[int], bool, bool]:
    """NESdev's sprite evaluation for `line`, from OAMADDR 0: the temp OAM
    afterwards, whether the overflow flag is set, and whether sprite 0 is in
    range."""
    oam = stored(oam)
    height = 16 if tall else 8
    temp = [0xFF] * 32
    found = 0
    sprite_zero = False

    def in_range(y: int) -> bool:
        return 0 <= line - y < height

    # Steps 1 and 2
    n = 0
    while n < 64 and found < 8:
        y = oam[4 * n]
        temp[4 * found] = y
        if in_range(y):
            if n == 0:
                sprite_zero = True
            temp[4 * found + 1:4 * found + 4] = oam[4 * n + 1:4 * n + 4]
            found += 1
        n += 1
    # Step 3: the buggy search for a ninth sprite
    overflow = False
    m = 0
    while n < 64:
        if in_range(oam[4 * n + m]):
            overflow = True
            break
        n += 1
        m = (m + 1) % 4
    return temp, overflow, sprite_zero


def pattern(tile: int, row: int, plane: int) -> int:
    """The test's pattern table: an arbitrary but fixed byte per tile, row
    and plane."""
    return (tile * 37 + row * 11 + plane * 101 + 0x5A) & 0xFF


def render(temp: list[int], line: int, tall: bool = False) -> list[tuple[int, int, bool, bool] | None]:
    """The sprite pixels of `line + 1` from the temp OAM evaluated on `line`:
    for each x, (pixel, palette, in front, lane 0) of the winning sprite, or
    None."""
    height = 16 if tall else 8
    pixels: list[tuple[int, int, bool, bool] | None] = [None] * 256
    for x in range(256):
        for slot in range(8):
            y, tile, attributes, left = temp[4 * slot:4 * slot + 4]
            if not 0 <= line - y < height or not left <= x < left + 8:
                continue
            row = line - y
            if attributes & 0x80:
                row = height - 1 - row
            bit = x - left if attributes & 0x40 else 7 - (x - left)
            low = (pattern(tile, row, 0) >> bit) & 1
            high = (pattern(tile, row, 1) >> bit) & 1
            if low or high:
                pixels[x] = (high << 1 | low, attributes & 3, not attributes & 0x20, slot == 0)
                break
    return pixels


async def setup(dut: "DUT") -> Ppu:
    ppu = Ppu(dut)
    dut.tall_sprites_O8_16.value = 0
    dut.pattern_data_PD.value = 0
    dut.clip_sprites_CLPO.value = 0
    await ppu.start()
    await ppu.dots(4)
    return ppu


async def load_oam(ppu: Ppu, oam: list[int]):
    """Write all of OAM through `$OAMADDR` and `$OAMDATA`, during vertical blank."""
    ppu.line, ppu.h = 241, 0
    await ppu.write("write_W3", 0)
    for byte in oam:
        await ppu.write("write_W4", byte)


async def clear_flags(ppu: Ppu):
    """Run the start of the pre-render line, which clears `$PPUSTATUS`'s flags."""
    ppu.line, ppu.h = PRE_RENDER_LINE, 0
    await ppu.dots(8)


async def run_line(ppu: Ppu, line: int, record_fetches: bool = False) -> list[int]:
    """Run all of `line`, from the end of the line before (so the counters
    start as they do on a real frame). Returns the bytes on OB during the
    sprite fetches, as the temp OAM is read: Y, tile, attributes and X for
    each sprite."""
    ppu.line, ppu.h = line - 1, 330
    await ppu.run_to(line)
    fetched: list[int] = []

    def watch(watched_line: int, h: int):
        if watched_line == line and 257 <= h <= 320 and (h - 257) % 8 < 4:
            fetched.append(int(ppu.dut.object_bus_OB.value))

    if record_fetches:
        ppu.watch.append(watch)
    await ppu.run_to(line + 1)
    if record_fetches:
        ppu.watch.remove(watch)
    return fetched


def random_oam(rng: random.Random, line: int, on_line: int) -> list[int]:
    """64 sprites, `on_line` of them on `line` (at random places in OAM),
    the rest well away from it."""
    oam = []
    hits = set(rng.sample(range(64), on_line))
    for n in range(64):
        y = line - rng.randrange(8) if n in hits else rng.choice([line + 9, line + 40, 0xF0, line - 30])
        oam += [y & 0xFF, rng.randrange(256), rng.randrange(256), rng.randrange(256)]
    return oam


@cocotb.test()
async def test_oam_read_write(dut: "DUT"):
    """In vertical blank, `$OAMDATA` writes store bytes at OAMADDR and step it,
    and reads return them without stepping it. Attribute bits 2-4 read 0."""
    ppu = await setup(dut)
    rng = random.Random(1)
    oam = [rng.randrange(256) for _ in range(256)]
    await load_oam(ppu, oam)
    # 256 writes have wrapped OAMADDR back to 0
    assert await ppu.read("read_R4") == stored(oam)[0], "OAMADDR didn't wrap to 0"
    assert await ppu.read("read_R4") == stored(oam)[0], "A $OAMDATA read stepped OAMADDR"
    for address in rng.sample(range(256), 64):
        await ppu.write("write_W3", address)
        value = await ppu.read("read_R4")
        assert value == stored(oam)[address], f"OAM[{address:#04x}] read {value:#04x}"
    # The bus is released without a read
    await ppu.dots(2)
    assert dut.bus_DB_out.value == 0xFF


@cocotb.test()
async def test_reads_during_clear(dut: "DUT"):
    """`$OAMDATA` reads during the temp OAM clear (dots 1-64) return $FF."""
    ppu = await setup(dut)
    await load_oam(ppu, [0x00] * 256)
    ppu.line, ppu.h = 9, 330
    await ppu.run_to(10, 10)
    assert await ppu.read("read_R4") == 0xFF
    await ppu.run_to(10, 50)
    assert await ppu.read("read_R4") == 0xFF


@cocotb.test()
async def test_temp_oam(dut: "DUT"):
    """Evaluation copies the first 8 sprites on the line into the temp OAM,
    in OAM order, then the last Y position it read, then $FF, which the
    sprite fetches read back."""
    ppu = await setup(dut)
    rng = random.Random(2)
    for line, on_line in ((20, 0), (37, 1), (100, 3), (150, 8), (200, 12), (239, 64)):
        oam = random_oam(rng, line, on_line)
        await load_oam(ppu, oam)
        expected, _, _ = evaluate(oam, line)
        fetched = await run_line(ppu, line, record_fetches=True)
        assert fetched == expected, (
            f"Line {line}, {on_line} sprites: fetched {[hex(b) for b in fetched]}, "
            f"expected {[hex(b) for b in expected]}"
        )


@cocotb.test()
async def test_oamaddr_after_fetches(dut: "DUT"):
    """OAMADDR is 0 after a rendered line, whatever it was before."""
    ppu = await setup(dut)
    oam = list(range(256))
    await load_oam(ppu, oam)
    await ppu.write("write_W3", 0x45)
    await run_line(ppu, 30)
    ppu.line, ppu.h = 241, 0
    assert await ppu.read("read_R4") == stored(oam)[0]


@cocotb.test()
async def test_sprite_overflow(dut: "DUT"):
    """The overflow flag (`$PPUSTATUS` bit 5) is set as NESdev's evaluation says,
    including the false positives and negatives of the diagonal search, and
    it's cleared on the pre-render line."""
    ppu = await setup(dut)
    rng = random.Random(3)
    line = 120
    cases = [random_oam(rng, line, count) for count in (8, 9, 10, 8, 9, 9, 16, 30)]
    # Eight sprites on the line, then one off it, then one whose Y is on
    # the line but whose tile (what the diagonal search reads) isn't: a
    # false negative. Every other byte is off the line.
    false_negative = [0xF0] * 256
    for n in range(8):
        false_negative[4 * n] = line
    false_negative[4 * 9:4 * 10] = [line, 0xF0, 0xF0, 0xF0]
    cases.append(false_negative)
    # ... and one off the line whose tile looks like a Y on it: a false
    # positive
    false_positive = [0xF0] * 256
    for n in range(8):
        false_positive[4 * n] = line
    false_positive[4 * 9 + 1] = line - 3
    cases.append(false_positive)
    assert evaluate(false_negative, line)[1] is False
    assert evaluate(false_positive, line)[1] is True

    for case, oam in enumerate(cases):
        await load_oam(ppu, oam)
        await clear_flags(ppu)
        ppu.line, ppu.h = 241, 0
        assert await ppu.read("read_R2") == 0xDF, f"Case {case}: flag not cleared"
        await run_line(ppu, line)
        _, overflow, _ = evaluate(oam, line)
        value = await ppu.read("read_R2")
        assert value == (0xFF if overflow else 0xDF), (
            f"Case {case}: $PPUSTATUS read {value:#04x}, expected overflow={overflow}"
        )


@cocotb.test()
async def test_sprite_zero_flag(dut: "DUT"):
    """SPR0_EV is high through a line when sprite 0 was in range on the line
    before, whichever slot... sprite 0 always gets the first."""
    ppu = await setup(dut)
    oam = [0xF0, 0, 0, 0] * 64
    oam[0] = 50
    oam[4 * 5] = 52
    await load_oam(ppu, oam)
    await run_line(ppu, 54)
    await ppu.run_to(55, 100)
    assert dut.sprite_zero_SPR0_EV.value == 1, "Sprite 0 was on line 54"
    # Line 60: sprite 5 is on it, sprite 0 isn't
    oam[4 * 5] = 58
    await load_oam(ppu, oam)
    await run_line(ppu, 60)
    await ppu.run_to(61, 100)
    assert dut.sprite_zero_SPR0_EV.value == 0, "Sprite 0 wasn't on line 60"


async def render_line(ppu: Ppu, oam: list[int], line: int, clip_to: int = 0):
    """Evaluate `line`, supplying the sprites' pattern bytes during the
    fetches as VRAM would, then record the sprite pixels of `line + 1`."""
    temp, _, _ = evaluate(oam, line)
    dut = ppu.dut
    rng = random.Random(line)

    def supply(watched_line: int, h: int) -> dict[str, int]:
        # Pattern bytes are on PD during the sixth and eighth dots of each
        # sprite's fetch; anything else is on it the rest of the time
        if watched_line == line and 257 <= h <= 320 and (h - 257) % 8 in (5, 7):
            slot = (h - 257) // 8
            y, tile, attributes, _ = temp[4 * slot:4 * slot + 4]
            row = line - y
            if attributes & 0x80:
                row = 7 - row
            return {"pattern_data_PD": pattern(tile, row & 7, int((h - 257) % 8 == 7))}
        return {"pattern_data_PD": rng.randrange(256)}

    pixels: dict[int, tuple[int, int, int]] = {}
    colors: dict[int, tuple[int, int]] = {}
    lane0: dict[int, int] = {}

    def watch(watched_line: int, h: int):
        # The pixel for x shows from dot x + 1's /PCLK, and SPR0HIT, which is
        # latched during PCLK, from dot x + 2's PCLK
        if watched_line == line + 1 and 1 <= h <= 257:
            colors[h - 1] = (int(dut.sprite_color_ZCOL.value), int(dut.sprite_in_front_ZPRIO.value))
            lane0[h - 2] = int(dut.sprite_zero_pixel_SPR0HIT.value)

    def clip(watched_line: int, h: int) -> tuple[dict[str, int], dict[str, int]]:
        # The clipper latches CLPO during /PCLK, so CLPO for pixel x is up
        # from dot x + 1's /PCLK to dot x + 2's PCLK, along with the pixel
        def clipped(dot: int) -> int:
            return int(watched_line == line + 1 and 1 <= dot <= clip_to)

        return {"clip_sprites_CLPO": clipped(h - 1)}, {"clip_sprites_CLPO": clipped(h)}

    ppu.drive.append(supply)
    ppu.drive_phases.append(clip)
    ppu.watch.append(watch)
    await run_line(ppu, line)
    await ppu.run_to(line + 1, 260)
    ppu.drive.remove(supply)
    ppu.drive_phases.remove(clip)
    ppu.watch.remove(watch)
    for x in range(256):
        pixels[x] = (*colors[x], lane0[x])
    return temp, pixels


def check_pixels(temp: list[int], line: int, pixels: dict[int, tuple[int, int, int]], clip_to: int = 0):
    expected = render(temp, line)
    for x in range(256):
        color, in_front, lane0 = pixels[x]
        want = None if x < clip_to else expected[x]
        if want is None:
            assert color & 3 == 0, f"x={x}: sprite pixel {color & 3} where there's none"
            assert lane0 == 0, f"x={x}: SPR0HIT without a pixel"
        else:
            pixel, palette, front, first = want
            assert (color & 3, color >> 2) == (pixel, palette), (
                f"x={x}: pixel {color & 3} palette {color >> 2}, expected {pixel} {palette}"
            )
            assert in_front == int(front), f"x={x}: priority {in_front}"
            assert lane0 == int(first), f"x={x}: SPR0HIT {lane0}"


@cocotb.test()
async def test_rendering(dut: "DUT"):
    """Sprites show their pattern from their X position, flipped as their
    attributes say, the lowest in OAM in front."""
    ppu = await setup(dut)
    line = 80
    oam = [0xF0, 0, 0, 0] * 64
    sprites = [
        (line - 0, 0x10, 0x00, 0),  # at the left edge
        (line - 3, 0x21, 0x41, 4),  # flipped horizontally, overlapping it
        (line - 7, 0x32, 0x82, 100),  # flipped vertically
        (line - 5, 0x43, 0x23, 103),  # behind the background, under the last
        (line - 1, 0x54, 0xC0, 250),  # off the right edge
        (line - 2, 0x65, 0x01, 255),
        (line - 6, 0x76, 0x22, 160),  # behind the background, over the next
        (line - 4, 0x87, 0x03, 163),
    ]
    for n, sprite in enumerate(sprites):
        oam[4 * n * 3:4 * n * 3 + 4] = list(sprite)
    await load_oam(ppu, oam)
    temp, pixels = await render_line(ppu, oam, line)
    check_pixels(temp, line, pixels)


@cocotb.test()
async def test_rendering_random(dut: "DUT"):
    """Random sprites, against NESdev's rules."""
    ppu = await setup(dut)
    rng = random.Random(4)
    for line, count in ((10, 4), (90, 8), (200, 11)):
        oam = random_oam(rng, line, count)
        await load_oam(ppu, oam)
        temp, pixels = await render_line(ppu, oam, line)
        check_pixels(temp, line, pixels)


@cocotb.test()
async def test_clipping(dut: "DUT"):
    """While CLPO is high (the left 8 pixels, when sprites are clipped), no
    sprite pixel shows."""
    ppu = await setup(dut)
    line = 40
    oam = [0xF0, 0, 0, 0] * 64
    oam[0:4] = [line, 0x10, 0x00, 2]
    oam[4:8] = [line - 1, 0x20, 0x01, 6]
    await load_oam(ppu, oam)
    temp, pixels = await render_line(ppu, oam, line, clip_to=8)
    check_pixels(temp, line, pixels, clip_to=8)
