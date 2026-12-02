"""Tests for sprite evaluation (`sprite_evaluation`).

The test plays the part of the OAM: a memory behind the evaluation's address
outputs, with the OAM's interface as `oam.vhdl` documents it. A byte is read
onto the object bus during `/PCLK`, held through PCLK, and copied to the temp
OAM on the next `/PCLK` when the copy conditions hold. The dots 1-64 clear
reads $FF. The expected results are NESdev's ("PPU OAM", "PPU registers",
"PPU sprite evaluation"), from `evaluate()` in the sprite unit's testbench:

- `$OAMADDR` loads OAMADDR, each `$OAMDATA` write steps it, and the sprite fetches
  leave it at 0.
- Evaluation copies the first 8 sprites in range into the temp OAM, then the
  Y position of every sprite read after them into the next slot, and sets
  the overflow flag the way the diagonal search does.
- The overflow flag reads as `$PPUSTATUS` bit 5 until the pre-render line clears
  it, and SPR0_EV says whether sprite 0 was in range.
"""

import random
from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.sprites.sprite_timing import PRE_RENDER_LINE, Ppu
from cores.ricoh_2c02.sprites.verify_sprite_unit import evaluate, random_oam, stored

if TYPE_CHECKING:
    from sprite_evaluation import SpriteEvaluation as DUT


class Oam:
    """The OAM, as the evaluation sees it."""

    def __init__(self, dut: "DUT"):
        self.dut = dut
        self.main = [0xF0] * 256
        self.temp = [0xFF] * 32
        self.bus = 0xFF
        self.output = 0xFF

    def load(self, contents: list[int]):
        """Set the main OAM, as `$OAMDATA` writes in vertical blank would."""
        self.main = stored(contents)

    def phase(self, phase: str, _: int):
        dut = self.dut
        if phase == "pclk":
            if not dut.blank_BLNK.value:
                self.output = self.bus
            return
        address = int(dut.oam_address_OAM.value)
        temp = bool(dut.temp_oam_OAM8.value)
        copy = (
            not dut.blank_BLNK.value and not dut.sprite_overflow_SPR_OV.value
            and dut.h0_delayed_H0_DD.value and not dut.temp_full_OAMCTR2.value
            and dut.visible_VIS.value
        )
        if copy:
            if temp:
                self.temp[address >> 3] = self.output
            else:
                self.main[address] = self.output & 0xE3 if address % 4 == 2 else self.output
        value = self.temp[address >> 3] if temp else self.main[address]
        if dut.init_temp_I_OAM2.value:
            value = 0xFF
        self.bus = value
        dut.object_bus_OB.value = value


async def setup(dut: "DUT") -> tuple[Ppu, Oam]:
    ppu = Ppu(dut)
    dut.object_bus_OB.value = 0xFF
    dut.oam_fetch_OFETCH.value = 0
    dut.tall_sprites_O8_16.value = 0
    await ppu.start()
    oam = Oam(dut)
    ppu.clock.monitors.append(oam.phase)
    ppu.line, ppu.h = 241, 0
    await ppu.dots(4)
    return ppu, oam


async def oamaddr(ppu: Ppu) -> int:
    """OAMADDR, as it addresses the OAM in vertical blank."""
    ppu.line, ppu.h = 241, 0
    await ppu.dots(2)
    assert ppu.dut.temp_oam_OAM8.value == 0
    return int(ppu.dut.oam_address_OAM.value)


async def run_line(ppu: Ppu, line: int):
    """Run `line`, from before the sprite fetches of the line before, which
    leave OAMADDR at 0, as on a real frame."""
    ppu.line, ppu.h = line - 1, 250
    await ppu.run_to(line + 1)


@cocotb.test()
async def test_oamaddr(dut: "DUT"):
    """`$OAMADDR` loads OAMADDR, and each `$OAMDATA` write (OFETCH) steps it,
    wrapping from $FF to 0."""
    ppu, _ = await setup(dut)
    for start in (0x00, 0x37, 0xFE):
        await ppu.write("write_W3", start)
        assert await oamaddr(ppu) == start, f"$OAMADDR write of {start:#04x}"
        for step in range(1, 4):
            await ppu.dots(1, {"oam_fetch_OFETCH": 1})
            await ppu.dots(2)
            assert await oamaddr(ppu) == (start + step) & 0xFF, f"From {start:#04x}, {step} writes"


@cocotb.test()
async def test_oamaddr_after_fetches(dut: "DUT"):
    """The sprite fetches leave OAMADDR at 0."""
    ppu, _ = await setup(dut)
    await ppu.write("write_W3", 0x45)
    await run_line(ppu, 30)
    assert await oamaddr(ppu) == 0


@cocotb.test()
async def test_temp_oam(dut: "DUT"):
    """The temp OAM ends up as NESdev's evaluation says, for 0 to 64
    sprites on the line."""
    rng = random.Random(10)
    ppu, oam = await setup(dut)
    for line, on_line in ((20, 0), (37, 1), (100, 3), (150, 8), (200, 12), (239, 64)):
        contents = random_oam(rng, line, on_line)
        oam.load(contents)
        ppu.line, ppu.h = line - 1, 250
        await ppu.run_to(line, 257)
        want, _, sprite_zero = evaluate(contents, line)
        assert oam.temp == want, (
            f"Line {line}, {on_line} sprites: temp OAM {[hex(b) for b in oam.temp]}, "
            f"expected {[hex(b) for b in want]}"
        )
        await ppu.run_to(line + 1, 100)
        assert dut.sprite_zero_SPR0_EV.value == int(sprite_zero), f"Line {line}: SPR0_EV"


@cocotb.test()
async def test_sprite_overflow(dut: "DUT"):
    """The overflow flag follows the diagonal search, reads as `$PPUSTATUS` bit 5,
    and the pre-render line clears it."""
    rng = random.Random(11)
    line = 120
    cases = [random_oam(rng, line, count) for count in (8, 9, 10, 16)]
    false_negative = [0xF0] * 256
    for n in range(8):
        false_negative[4 * n] = line
    false_negative[4 * 9:4 * 10] = [line, 0xF0, 0xF0, 0xF0]
    false_positive = [0xF0] * 256
    for n in range(8):
        false_positive[4 * n] = line
    false_positive[4 * 9 + 1] = line - 3
    cases += [false_negative, false_positive]
    ppu, oam = await setup(dut)
    for case, contents in enumerate(cases):
        oam.load(contents)
        ppu.line, ppu.h = PRE_RENDER_LINE, 0
        await ppu.dots(8)
        ppu.line, ppu.h = 241, 0
        assert await ppu.read("read_R2") == 0xDF, f"Case {case}: flag not cleared"
        await run_line(ppu, line)
        _, overflow, _ = evaluate(contents, line)
        value = await ppu.read("read_R2")
        assert value == (0xFF if overflow else 0xDF), f"Case {case}: $PPUSTATUS read {value:#04x}"
    await ppu.dots(2)
    assert dut.bus_DB_out.value == 0xFF, "Drove the bus without a read"


@cocotb.test()
async def test_tall_sprites(dut: "DUT"):
    """With 8x16 sprites, a sprite is in range for 16 lines."""
    rng = random.Random(12)
    line = 77
    contents = [0xF0] * 256
    for n, offset in enumerate(rng.sample(range(16), 6)):
        contents[4 * n * 5:4 * n * 5 + 4] = [line - offset, n, 0, n * 20]
    ppu, oam = await setup(dut)
    oam.load(contents)
    dut.tall_sprites_O8_16.value = 1
    ppu.line, ppu.h = line - 1, 250
    await ppu.run_to(line, 257)
    want, _, _ = evaluate(contents, line, tall=True)
    assert oam.temp == want, f"temp OAM {[hex(b) for b in oam.temp]}"
