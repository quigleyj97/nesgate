"""Tests for the DVI controller (`dvi_controller`), end to end.

The `test` script builds it with a small frame (see `timing.Timing`), so the
test can check three whole frames bit by bit. Each pixel clock cycle, the
test reads `x` and `y` and drives a random colour, as a frame buffer would,
and records the timing generator's sync levels and data enable for that
pixel. It deserializes `lane_bits` (`tmds.deserialize`), and checks every
character against the DVI spec: the encoding of the pixel's colour
(`tmds.encode`) on visible pixels, with blue on channel 0, green on 1 and red
on 2, and control tokens during blanking, with HSYNC (C0) and VSYNC (C1) on
channel 0. The timing itself is `verify_video_timing.py`'s job.

The pixel and shift clocks' rising edges line up, so a pixel goes out from
the third shift clock edge after the pixel clock edge that ends its cycle
(see `verify_tmds_serializer.py`).
"""

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

from cores.video.timing import Timing
from cores.video.tmds import (
    CLOCK_CHARACTER,
    CONTROL_TOKENS,
    decode,
    deserialize,
    encode,
)

if TYPE_CHECKING:
    from dvi_controller import DviController as DUT

SHIFT_PERIOD = 2
PIXEL_PERIOD = 5 * SHIFT_PERIOD
CHANNELS = {0: "blue", 1: "green", 2: "red"}


@dataclass(frozen=True)
class Pixel:
    """What the controller samples at the end of a pixel clock cycle"""

    x: int
    y: int
    colour: int
    data_enable: int
    hsync: int
    vsync: int


def expected_characters(pixels: list[Pixel], channel: int) -> list[int]:
    """What the DVI spec says a channel sends for the pixels, starting
    from a disparity of 0"""
    count = 0
    characters = []
    for pixel in pixels:
        if pixel.data_enable:
            character, count = encode(pixel.colour >> 8 * channel & 0xFF, count)
        else:
            control = (pixel.vsync << 1 | pixel.hsync) if channel == 0 else 0
            character, count = CONTROL_TOKENS[control], 0
        characters.append(character)
    return characters


@cocotb.test()
async def verify_frames(dut: "DUT"):
    timing = Timing.from_environment()
    frame = timing.h_total * timing.v_total
    rng = random.Random(0)

    dut.video_data.value = 0
    cocotb.start_soon(Clock(dut.shift_clock, SHIFT_PERIOD, unit="ns").start(start_high=False))
    cocotb.start_soon(Clock(dut.pixel_clock, PIXEL_PERIOD, unit="ns").start(start_high=False))

    async def drive_pixels(pixels: list[Pixel]):
        while True:
            await RisingEdge(dut.pixel_clock)
            await FallingEdge(dut.pixel_clock)
            colour = rng.randrange(1 << 24)
            dut.video_data.value = colour
            pixels.append(Pixel(
                x=int(dut.x.value),
                y=int(dut.y.value),
                colour=colour,
                data_enable=int(dut.timing.data_enable.value),
                hsync=int(dut.timing.hsync.value),
                vsync=int(dut.timing.vsync.value),
            ))

    pixels: list[Pixel] = []
    cocotb.start_soon(drive_pixels(pixels))
    samples = []
    for _ in range(5 * (3 * frame + 2)):
        await RisingEdge(dut.shift_clock)
        await FallingEdge(dut.shift_clock)
        samples.append(int(dut.lane_bits.value))

    # Pixel clock edge k is shift clock edge 2 + 5k, and its characters go
    # out from shift clock edge 2 + 5k + 3. Edge 0 samples (0, 0) in the
    # colour the test starts with, and the pixels recorded start with the
    # cycle that edge 1 ends.
    start, lanes = deserialize(samples)
    assert start == 5
    inactive = 1 - timing.sync_active
    pixels = [Pixel(x=0, y=0, colour=0, data_enable=1, hsync=inactive, vsync=inactive), *pixels][:3 * frame]
    assert len(pixels) == 3 * frame
    assert all(len(lane) >= len(pixels) for lane in lanes)

    for index, clock in enumerate(lanes[3][:len(pixels)]):
        assert clock == CLOCK_CHARACTER, f"Clock lane sent {clock:#012b} in character {index}"

    for channel, colour in CHANNELS.items():
        expected = expected_characters(pixels, channel)
        for pixel, character, wanted in zip(pixels, lanes[channel], expected):
            assert character == wanted, f"{colour} at {pixel}: sent {character:#012b}, expected {wanted:#012b}"
            if pixel.data_enable:
                assert decode(character) == ("video", pixel.colour >> 8 * channel & 0xFF)

    # The frames really did have every combination of sync levels
    controls = {decode(character) for character in lanes[0][:len(pixels)]}
    assert {("control", control) for control in CONTROL_TOKENS} <= controls
    assert sum(pixel.data_enable for pixel in pixels) == 3 * timing.h_active * timing.v_active
