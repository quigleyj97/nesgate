"""Tests for the TMDS serializer (`tmds_serializer`).

Characters change on each pixel clock edge, as the encoders' registers do,
and the serializer shifts them out two bits per shift clock, five shift
clocks per character. The tests deserialize `lane_bits` (`tmds.deserialize`)
and check that each channel's characters come out whole and in order, and
that the clock lane sends `0000011111` in step with them.
"""

import random
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from cores.video.tmds import CLOCK_CHARACTER, deserialize

if TYPE_CHECKING:
    from tmds_serializer import TmdsSerializer as DUT

SHIFT_PERIOD = 2
PIXEL_PERIOD = 5 * SHIFT_PERIOD


async def serialize(dut: "DUT", characters: list[list[int]], pixel_delay: int) -> list[int]:
    """Offer each pixel's three characters (channels 0-2) on a pixel clock
    edge, and return `lane_bits` after every shift clock edge.

    Counting from when the pixel clock starts, the shift clock rises at 1,
    3, 5, ... ns and the pixel clock at `pixel_delay` + 5, 15, 25, ... ns, so
    with no delay its edges line up with every fifth shift clock edge, the
    way a PLL makes them. Shift clock edge 2 + 5k then lines up with pixel
    clock edge k, which latches `characters[k]`."""
    # Run the shift clock alone first, to shift out whatever an earlier test
    # left in the serializer
    cocotb.start_soon(Clock(dut.shift_clock, SHIFT_PERIOD, unit="ns").start(start_high=False))
    for _ in range(15):
        await FallingEdge(dut.shift_clock)

    async def pixel_clock():
        if pixel_delay:
            await Timer(pixel_delay, unit="ns")
        await Clock(dut.pixel_clock, PIXEL_PERIOD, unit="ns").start(start_high=False)

    cocotb.start_soon(pixel_clock())

    async def offer():
        for channels in characters:
            await RisingEdge(dut.pixel_clock)
            dut.characters.value = channels[0] | channels[1] << 10 | channels[2] << 20

    cocotb.start_soon(offer())
    samples = []
    for _ in range(5 * (len(characters) + 2)):
        await RisingEdge(dut.shift_clock)
        await FallingEdge(dut.shift_clock)
        samples.append(int(dut.lane_bits.value))
    return samples


def random_characters(seed: int) -> list[list[int]]:
    rng = random.Random(seed)
    return [[rng.randrange(1 << 10) for _ in range(3)] for _ in range(64)]


def check_lanes(lanes: list[list[int]], characters: list[list[int]]):
    """Each channel sent the characters in order, and the clock lane sent
    `CLOCK_CHARACTER` alongside each one."""
    sent = len(characters)
    assert len(lanes[3]) >= sent
    for index, clock in enumerate(lanes[3][:sent]):
        assert clock == CLOCK_CHARACTER, f"Clock lane sent {clock:#012b} in character {index}"
    for channel in range(3):
        expected = [pixel[channel] for pixel in characters]
        assert lanes[channel][:sent] == expected, f"Channel {channel}"


@cocotb.test()
async def verify_aligned_clocks(dut: "DUT"):
    """With the clocks' edges lined up, each pixel's characters go out from
    the third shift clock edge after the pixel clock edge that latched
    them: `characters[k]` from shift clock edge 2 + 5k + 3."""
    characters = random_characters(0)
    start, lanes = deserialize(await serialize(dut, characters, pixel_delay=0))
    assert start == 5
    check_lanes(lanes, characters)


@cocotb.test()
async def verify_offset_clocks(dut: "DUT"):
    """The serializer finds the character boundaries whatever the phase
    between the clocks: here the pixel clock rises halfway between two
    shift clock edges."""
    characters = random_characters(1)
    _, lanes = deserialize(await serialize(dut, characters, pixel_delay=SHIFT_PERIOD // 2))
    check_lanes(lanes, characters)
