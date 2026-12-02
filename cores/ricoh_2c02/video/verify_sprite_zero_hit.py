"""Tests for the sprite 0 hit flag (`sprite_zero_hit`), `$PPUSTATUS` bit 6.

As NESdev documents it, the flag is set as soon as an opaque pixel of sprite 0
overlaps an opaque background pixel in the visible part of a line, whatever the
sprite's priority. It stays set until the end of vertical blank (dot 1 of the
pre-render line), so reading `$PPUSTATUS` doesn't clear it.
"""

from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from sprite_zero_hit import SpriteZeroHit as DUT


async def setup(dut: "DUT") -> PixelClock:
    clock = PixelClock(dut)
    dut.background_color_BGC.value = 0
    dut.sprite_zero_opaque_SPR0HIT.value = 0
    dut.sprite_zero_on_line_SPR0_EV.value = 0
    dut.visible_VIS.value = 0
    dut.read_R2.value = 0
    dut.vblank_clear_RESCL.value = 1
    await clock.start()
    await clock.dot()
    dut.vblank_clear_RESCL.value = 0
    await clock.dot()
    return clock


async def read_flag(dut: "DUT", clock: PixelClock) -> int:
    """Read `$PPUSTATUS`, and return bit 6."""
    dut.read_R2.value = 1
    await clock.dot()
    value = int(dut.bus_DB_out.value)
    dut.read_R2.value = 0
    assert value | 0x40 == 0xFF, f"Drove bits other than 6: ${value:02X}"
    return (value >> 6) & 1


async def overlap(
    dut: "DUT", clock: PixelClock, background: int = 1, opaque: int = 1, on_line: int = 1,
    visible: int = 1,
):
    """One dot with the given pixels."""
    dut.background_color_BGC.value = background
    dut.sprite_zero_opaque_SPR0HIT.value = opaque
    dut.sprite_zero_on_line_SPR0_EV.value = on_line
    dut.visible_VIS.value = visible
    await clock.dot()
    dut.background_color_BGC.value = 0
    dut.sprite_zero_opaque_SPR0HIT.value = 0
    dut.visible_VIS.value = 0
    await clock.dot()


@cocotb.test()
async def test_hit(dut: "DUT"):
    """An opaque sprite 0 pixel over any opaque background pixel sets the
    flag."""
    clock = await setup(dut)
    for background in (1, 2, 3):
        assert await read_flag(dut, clock) == 0, "Set before the hit"
        await overlap(dut, clock, background=background)
        assert await read_flag(dut, clock) == 1, f"No hit over background pixel {background}"
        await clock.dot(pclk={"vblank_clear_RESCL": 1})


@cocotb.test()
async def test_no_hit(dut: "DUT"):
    """No hit over a transparent background pixel, with sprite 0's pixel
    transparent, with sprite 0 not on the line, or outside the visible
    part of the line."""
    clock = await setup(dut)
    await overlap(dut, clock, background=0)
    await overlap(dut, clock, opaque=0)
    await overlap(dut, clock, on_line=0)
    await overlap(dut, clock, visible=0)
    assert await read_flag(dut, clock) == 0, "A hit without an overlap"


@cocotb.test()
async def test_stays_set(dut: "DUT"):
    """Once set, the flag stays set through reads of `$PPUSTATUS` and frames of
    dots, until the end of vertical blank clears it."""
    clock = await setup(dut)
    await overlap(dut, clock)
    for _ in range(3):
        assert await read_flag(dut, clock) == 1, "A read cleared the flag"
    await clock.run(500)
    assert await read_flag(dut, clock) == 1, "The flag didn't hold"
    await clock.dot(pclk={"vblank_clear_RESCL": 1})
    assert await read_flag(dut, clock) == 0, "The end of vertical blank didn't clear it"


@cocotb.test()
async def test_clear_wins(dut: "DUT"):
    """A hit in the same dot as the end of vertical blank doesn't stick."""
    clock = await setup(dut)
    dut.vblank_clear_RESCL.value = 1
    await overlap(dut, clock)
    dut.vblank_clear_RESCL.value = 0
    await clock.dot()
    assert await read_flag(dut, clock) == 0


@cocotb.test()
async def test_bus_released(dut: "DUT"):
    """The flag only drives the bus while `$PPUSTATUS` is read."""
    clock = await setup(dut)
    dut.read_R2.value = 1
    await clock.dot()
    assert dut.bus_DB_out.value == 0xBF, "Didn't drive bit 6 low"
    dut.read_R2.value = 0
    await clock.dot()
    assert dut.bus_DB_out.value == 0xFF, "Drove the bus without a read"
