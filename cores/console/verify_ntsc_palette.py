"""Tests for the RGB palette (`ntsc_palette`).

The reference decodes each colour as a TV's demodulator would, numerically:
it samples the 2C02's signal at the 12 half `CLK`s of a subcarrier cycle
(each hue a half `CLK` ahead of the one before it, as `video_generator.vhdl`
describes the phase shifter), takes luma as the average and chroma as the
first harmonic, measured from the colour burst's phase (hue 8), and converts
YUV to RGB by BT.601. The levels are NESdev's, as listed in
`video_generator.vhdl`. Independently of that model, the hues NESdev names
blue, red and green have to come out that way.
"""

import cmath
import math
from typing import TYPE_CHECKING

import cocotb
from cocotb.triggers import Timer

if TYPE_CHECKING:
    from ntsc_palette import NtscPalette as DUT

#: Each luma's low and high levels, in volts
LOW = (0.228, 0.312, 0.552, 0.880)
HIGH = (0.616, 0.840, 1.100, 1.100)
#: Blanking (black) and white
BLACK = 0.312
WHITE = 1.100
BURST_HUE = 8


def level(color: int, sample: int) -> float:
    """The signal of `color` at half `CLK` `sample` of a subcarrier cycle.
    Hue H's wave is high for 6 of the 12, and starts a half `CLK` earlier
    than hue H - 1's."""
    luma, hue = color >> 4, color & 0x0F
    if hue >= 14:
        return BLACK
    if hue == 0:
        return HIGH[luma]
    if hue == 13:
        return LOW[luma]
    return HIGH[luma] if (hue + sample) % 12 < 6 else LOW[luma]


def harmonic(samples: list[float]) -> complex:
    """The subcarrier's component of 12 samples: its amplitude, and its phase,
    ahead of a cosine that peaks at sample 0."""
    return sum(s * cmath.exp(-2j * math.pi * n / 12) for n, s in enumerate(samples)) * 2 / 12


def reference(color: int) -> tuple[int, int, int]:
    samples = [(level(color, n) - BLACK) / (WHITE - BLACK) for n in range(12)]
    y = sum(samples) / 12
    burst = harmonic([level(BURST_HUE, n) for n in range(12)])
    # The burst is on the -U axis
    chroma = harmonic(samples) * cmath.exp(1j * (math.pi - cmath.phase(burst)))
    u, v = chroma.real, chroma.imag
    rgb = (y + 1.13983 * v, y - 0.39465 * u - 0.58060 * v, y + 2.03211 * u)
    return tuple(round(255 * min(1.0, max(0.0, c))) for c in rgb)  # type: ignore[return-value]


async def lookup(dut: "DUT", color: int) -> tuple[int, int, int]:
    dut.color.value = color
    await Timer(1, unit="ns")
    value = int(dut.rgb.value)
    return value >> 16, (value >> 8) & 0xFF, value & 0xFF


@cocotb.test()
async def test_every_color(dut: "DUT"):
    """Every colour matches the reference decoder, to within rounding."""
    wrong = []
    for color in range(64):
        got, want = await lookup(dut, color), reference(color)
        if any(abs(g - w) > 1 for g, w in zip(got, want)):
            wrong.append(f"${color:02X}: {got} != {want}")
    assert not wrong, ", ".join(wrong)


@cocotb.test()
async def test_greys_and_black(dut: "DUT"):
    """Hues $x0 and $xD are grey, $xE and $xF black, $20 and $30 white, and
    $0D (below black) black."""
    for color in range(64):
        r, g, b = await lookup(dut, color)
        hue = color & 0x0F
        if hue in (0x0, 0xD):
            assert r == g == b, f"${color:02X} isn't grey: {(r, g, b)}"
        if hue >= 0xE or color == 0x0D:
            assert (r, g, b) == (0, 0, 0), f"${color:02X} isn't black: {(r, g, b)}"
    assert await lookup(dut, 0x20) == (255, 255, 255)
    assert await lookup(dut, 0x30) == (255, 255, 255)
    greys = [(await lookup(dut, luma << 4))[0] for luma in range(3)]
    assert greys == sorted(greys) and len(set(greys)) == 3, f"Greys out of order: {greys}"


@cocotb.test()
async def test_hue_names(dut: "DUT"):
    """NESdev's palette names: hue 2 is blue, 6 red and 10 green."""
    for luma in range(3):
        for hue, channel, name in ((0x2, 2, "blue"), (0x6, 0, "red"), (0xA, 1, "green")):
            color = luma << 4 | hue
            rgb = await lookup(dut, color)
            assert rgb.index(max(rgb)) == channel, f"${color:02X} isn't {name}: {rgb}"
