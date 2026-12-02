"""Tests for the DVI controller (`dvi_controller`), end to end.

Deserializes each channel's differential pair and checks its characters
against the DVI spec's encoding (`tmds.encode`) of that channel's colour:
blue on channel 0, green on 1, red on 2. The controller only sends video
characters so far, so the disparity runs on from power-up, where it's 0.

A character lasts 10 bit clocks, and character `j` goes out on rising edges
`10j + 1` to `10j + 10`. The pixel on `video_data` at edge `10j + 5` (when the
TMDS clock rises) is sent as character `j + 1`. Character 0 is whatever the
encoders held at power-up.
"""

import random
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

from cores.video.tmds import decode, encode

if TYPE_CHECKING:
    from dvi_controller import DviController as DUT

CHANNELS = {0: "blue", 1: "green", 2: "red"}


@cocotb.test()
async def verify_random_pixels(dut: "DUT"):
    rng = random.Random(0)
    pixels = [rng.randrange(1 << 24) for _ in range(200)]
    cocotb.start_soon(Clock(dut.bit_clock, 2, unit="ns").start(start_high=False))
    dut.video_data.value = pixels[0]

    bits: dict[int, list[int]] = {channel: [] for channel in CHANNELS}
    for edge in range(1, 10 * (len(pixels) + 1) + 1):
        await RisingEdge(dut.bit_clock)
        await FallingEdge(dut.bit_clock)
        pairs = int(dut.differential_output.value)
        for channel, colour in CHANNELS.items():
            positive, negative = pairs >> 2 * channel & 1, pairs >> 2 * channel + 1 & 1
            assert positive != negative, f"{colour} pair isn't differential after edge {edge}"
            bits[channel].append(positive)
        # Hold each pixel from the end of one character to past the next
        # character's edge 5
        if edge % 10 == 0 and edge // 10 < len(pixels):
            dut.video_data.value = pixels[edge // 10]

    for channel, colour in CHANNELS.items():
        stream = bits[channel]
        sent = [sum(bit << i for i, bit in enumerate(stream[start:start + 10])) for start in range(10, len(stream), 10)]
        count = 0
        for index, (pixel, character) in enumerate(zip(pixels, sent, strict=True)):
            value = pixel >> 8 * channel & 0xFF
            expected, count = encode(value, count)
            assert character == expected, (
                f"{colour} character {index + 1} ({value:#04x}): sent {character:#012b}, expected {expected:#012b}"
            )
            assert decode(character) == ("video", value)
