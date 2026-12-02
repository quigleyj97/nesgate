"""Tests for the video generator (`video_generator`).

The generator picks one of the DAC's levels every half `CLK`. The tests turn
the level into NESdev's measured voltage, and check each half `CLK` against
NESdev's description of the NTSC signal:

- Colour `$LH` is a square wave of 12 half `CLK`s between luma `L`'s low
  (`$LD`) and high (`$L0`) levels, high while `(H + phase) % 12 < 6`, where
  `phase` counts half `CLK`s. Hue 0 is always high, hue `$D` always low, and
  `$xE`/`$xF` are the black of `$1D`.
- The colour burst is the same wave as hue 8, between its own two levels.
- Sync is its own level, and blanking is the black of `$1D`.
- Each emphasis bit attenuates the signal while the wave of hue `$C` (red),
  `$4` (green) or `$8` (blue) is high, except for `$xE`/`$xF`.

The subcarrier runs freely, so the phase at which a test starts is found from
the colour burst first.
"""

from typing import TYPE_CHECKING

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge

from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from video_generator import VideoGenerator as DUT

#: Each DAC line's voltage on a terminated 2C02, as NESdev measured it
LINE_VOLTS = [0.048, 0.148, 0.228, 0.312, 0.524, 0.552, 0.616, 0.840, 0.880, 1.100]
SYNC = 0.048
BURST_LOW, BURST_HIGH = 0.148, 0.524
#: Luma 0-3's low (`$xD`) and high (`$x0`) levels
LUMA_LOW = [0.228, 0.312, 0.552, 0.880]
LUMA_HIGH = [0.616, 0.840, 1.100, 1.100]
BLACK = 0.312

#: Each emphasis bit (`$PPUMASK` bit 5, 6, 7) and the hue it's in phase with
EMPHASIS_HUES = [0xC, 0x4, 0x8]


def in_phase(hue: int, phase: int) -> bool:
    return (hue + phase) % 12 < 6


def color_volts(color: int, phase: int) -> float:
    """NESdev's voltage for a colour at a phase."""
    hue, level = color & 0x0F, color >> 4
    if hue > 13:
        level = 1
    low, high = LUMA_LOW[level], LUMA_HIGH[level]
    if hue == 0:
        low = high
    if hue > 12:
        high = low
    return high if in_phase(hue, phase) else low


def attenuated(color: int, emphasis: int, phase: int) -> bool:
    """Whether NESdev's emphasis attenuates a colour at a phase."""
    if color & 0x0F > 13:
        return False
    return any(emphasis >> bit & 1 and in_phase(hue, phase) for bit, hue in enumerate(EMPHASIS_HUES))


class Sampler:
    """Records the DAC level and `TINT` every half `CLK` (every metaclock
    cycle), numbered from the start of the test."""

    def __init__(self, dut: "DUT"):
        self.dut = dut
        #: (DAC lines, TINT) for each half CLK
        self.samples: list[tuple[int, int]] = []
        cocotb.start_soon(self._run())

    async def _run(self):
        while True:
            await RisingEdge(self.dut.metaclock)
            await ReadOnly()
            self.samples.append((int(self.dut.dac_level_L.value), int(self.dut.tint_TINT.value)))


class Signal:
    def __init__(self, dut: "DUT", clock: PixelClock, sampler: Sampler):
        self.dut = dut
        self.clock = clock
        self.sampler = sampler
        #: The phase of the first sample, found from the burst
        self.start_phase = 0

    async def show(
        self, color: int = 0, picture: int = 1, sync: int = 0, burst: int = 0, emphasis: int = 0,
    ) -> list[tuple[int, float, int]]:
        """Hold the inputs for four dots, and return the last two dots' half
        `CLK`s: each one's phase, voltage and `TINT`."""
        dut = self.dut
        dut.chroma_CC.value = color & 0x0F
        dut.luma_LL.value = color >> 4
        dut.picture_PICTURE.value = picture
        dut.sync_SYNC.value = sync
        dut.burst_BURST.value = burst
        dut.emphasis_red_TR.value = emphasis & 1
        dut.emphasis_green_TG.value = emphasis >> 1 & 1
        dut.emphasis_blue_TB.value = emphasis >> 2 & 1
        await self.clock.run(2)
        first = len(self.sampler.samples)
        await self.clock.run(2)
        result = []
        for index in range(first, len(self.sampler.samples)):
            lines, tint = self.sampler.samples[index]
            assert lines != 0 and lines & (lines - 1) == 0, f"DAC lines {lines:010b} aren't one-hot"
            result.append((self.start_phase + index, LINE_VOLTS[lines.bit_length() - 1], tint))
        return result


async def setup(dut: "DUT") -> Signal:
    clock = PixelClock(dut)
    dut.reset_RES.value = 1
    dut.chroma_CC.value = 0
    dut.luma_LL.value = 0
    dut.picture_PICTURE.value = 0
    dut.sync_SYNC.value = 0
    dut.burst_BURST.value = 0
    dut.emphasis_red_TR.value = 0
    dut.emphasis_green_TG.value = 0
    dut.emphasis_blue_TB.value = 0
    sampler = Sampler(dut)
    await clock.start()
    await clock.run(2)
    dut.reset_RES.value = 0
    await clock.run(4)
    signal = Signal(dut, clock, sampler)
    # The burst is hue 8's wave: find the phase it's at
    samples = await signal.show(picture=0, burst=1)
    for _, volts, _ in samples:
        assert volts in (BURST_LOW, BURST_HIGH), f"Burst at {volts} V"
    phases = [
        start for start in range(12)
        if all((volts == BURST_HIGH) == in_phase(8, start + phase) for phase, volts, _ in samples)
    ]
    assert len(phases) == 1, f"The burst isn't a 12 half CLK square wave: {samples}"
    signal.start_phase = phases[0]
    return signal


@cocotb.test()
async def test_colors(dut: "DUT"):
    """All 64 colours are NESdev's square waves, at the burst's phase."""
    signal = await setup(dut)
    for color in range(64):
        for phase, volts, tint in await signal.show(color):
            expected = color_volts(color, phase)
            assert volts == expected, f"${color:02X} at phase {phase % 12}: {volts} V, not {expected}"
            assert tint == 0, f"${color:02X} attenuated without emphasis"


@cocotb.test()
async def test_burst_phase_holds(dut: "DUT"):
    """The subcarrier runs on through the picture: a later burst is still in
    phase with the first."""
    signal = await setup(dut)
    await signal.show(0x21)
    await signal.show(0x16)
    for phase, volts, _ in await signal.show(picture=0, burst=1):
        assert (volts == BURST_HIGH) == in_phase(8, phase), "The burst moved"


@cocotb.test()
async def test_sync_and_blanking(dut: "DUT"):
    """Sync is the sync level, and blanking is the black of `$1D`, neither of
    them attenuated."""
    signal = await setup(dut)
    for _, volts, tint in await signal.show(picture=0, sync=1, emphasis=7):
        assert volts == SYNC and tint == 0, f"Sync at {volts} V, TINT {tint}"
    for _, volts, tint in await signal.show(0x30, picture=0, emphasis=7):
        assert volts == BLACK and tint == 0, f"Blanking at {volts} V, TINT {tint}"


@cocotb.test()
async def test_emphasis(dut: "DUT"):
    """Each combination of emphasis bits attenuates in the phases of its
    hues: 6 of 12 half CLKs for one bit, 10 for two, 12 for all three. Black
    (`$xE`/`$xF`) isn't attenuated."""
    signal = await setup(dut)
    for emphasis in range(1, 8):
        for color in (0x00, 0x16, 0x2D, 0x0E, 0x3F):
            samples = await signal.show(color, emphasis=emphasis)
            for phase, volts, tint in samples:
                assert volts == color_volts(color, phase), f"${color:02X} changed level"
                expected = attenuated(color, emphasis, phase)
                assert tint == expected, f"${color:02X} emphasis {emphasis:03b} phase {phase % 12}"
            if color & 0x0F < 14:
                count = sum(tint for _, _, tint in samples[:12])
                assert count == [6, 10, 12][emphasis.bit_count() - 1], f"{count} attenuated"


@cocotb.test()
async def test_pixel_outputs(dut: "DUT"):
    """The digital outputs give the colour shown, and whether it's shown:
    not during blanking, nor for black (`$xE`/`$xF`)."""
    signal = await setup(dut)
    for color, picture, shown in ((0x2A, 1, 1), (0x0E, 1, 0), (0x1F, 1, 0), (0x10, 0, 0)):
        await signal.show(color, picture=picture)
        assert dut.pixel_POUT.value == shown, f"${color:02X} POUT wasn't {shown}"
        assert dut.pixel_color.value == color, f"Colour {dut.pixel_color.value}, not ${color:02X}"
