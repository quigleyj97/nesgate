"""Tests for the packet assembler (`packet_assembler`), against the HDMI 1.4
specification's packet structure (Figure 5-4) and BCH codes (section
5.2.3.5), modelled in `hdmi.packet_characters`: the BCH parity there is the
remainder of a polynomial division by G(x), not the assembler's serial
form.

Each pixel clock cycle, the test sets the character and its packet, and
reads the assembler's bits for it in the middle of the cycle, before the
edge that ends it.
"""

import random
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from cores.video.hdmi import PACKET_LENGTH, Packet, bch_remainder, packet_characters

if TYPE_CHECKING:
    from packet_assembler import PacketAssembler as DUT

PERIOD = 10


def random_packet(rng: random.Random) -> Packet:
    return Packet(
        rng.randbytes(3),
        (rng.randbytes(7), rng.randbytes(7), rng.randbytes(7), rng.randbytes(7)),
    )


def set_packet(dut: "DUT", packet: Packet):
    dut.header.value = int.from_bytes(packet.header, "little")
    dut.subpackets.value = sum(int.from_bytes(subpacket, "little") << 56 * k
                               for k, subpacket in enumerate(packet.subpackets))


async def start(dut: "DUT"):
    dut.in_packet.value = 0
    dut.packet_character.value = 0
    set_packet(dut, Packet(bytes(3), (bytes(7), bytes(7), bytes(7), bytes(7))))
    cocotb.start_soon(Clock(dut.pixel_clock, PERIOD, unit="ns").start(start_high=False))
    await FallingEdge(dut.pixel_clock)


async def character_bits(dut: "DUT", character: int) -> tuple[int, int, int]:
    """Send a packet character, and return what the assembler puts on each
    channel for it: the header bit as channel 0's bit 2, and channels 1 and
    2's four bits."""
    dut.in_packet.value = 1
    dut.packet_character.value = character
    await Timer(PERIOD // 4, unit="ns")
    bits = (int(dut.header_bit.value) << 2, int(dut.channel_1.value), int(dut.channel_2.value))
    await RisingEdge(dut.pixel_clock)
    await FallingEdge(dut.pixel_clock)
    return bits


async def send(dut: "DUT", packet: Packet, characters: range = range(PACKET_LENGTH)) -> list[tuple[int, int, int]]:
    set_packet(dut, packet)
    return [await character_bits(dut, character) for character in characters]


async def idle(dut: "DUT", cycles: int):
    dut.in_packet.value = 0
    for _ in range(cycles):
        await RisingEdge(dut.pixel_clock)
    await FallingEdge(dut.pixel_clock)


def check(packet: Packet, sent: list[tuple[int, int, int]]):
    expected = packet_characters(packet)
    for index, (bits, wanted) in enumerate(zip(sent, expected)):
        assert bits == wanted, f"Character {index} of {packet}: sent {bits}, expected {wanted}"


@cocotb.test()
async def verify_null_packet(dut: "DUT"):
    """All zeros is a codeword, so a null packet is all zeros, parity
    included."""
    await start(dut)
    null = Packet(bytes(3), (bytes(7), bytes(7), bytes(7), bytes(7)))
    assert await send(dut, null) == [(0, 0, 0)] * PACKET_LENGTH


@cocotb.test()
async def verify_single_bits(dut: "DUT"):
    """A packet with one bit set in each block, at a different place each
    time, checks each data bit's place and its effect on the parity."""
    await start(dut)
    for index in range(56):
        header = bytearray(3)
        if index < 24:
            header[index // 8] = 1 << index % 8
        subpackets = []
        for k in range(4):
            subpacket = bytearray(7)
            bit = (index + 13 * k) % 56
            subpacket[bit // 8] = 1 << bit % 8
            subpackets.append(bytes(subpacket))
        packet = Packet(bytes(header), tuple(subpackets))  # type: ignore[arg-type]
        check(packet, await send(dut, packet))


@cocotb.test()
async def verify_random_packets(dut: "DUT"):
    """Random packets back to back, then with gaps between them, every block
    a BCH codeword."""
    await start(dut)
    rng = random.Random(0)
    for index in range(64):
        packet = random_packet(rng)
        sent = await send(dut, packet)
        check(packet, sent)
        assert bch_remainder([channel_0 >> 2 & 1 for channel_0, _, _ in sent]) == 0
        if index % 4 == 3:
            await idle(dut, rng.randrange(1, 5))


@cocotb.test()
async def verify_interrupted_packet(dut: "DUT"):
    """A packet cut short by the end of the island leaves nothing behind for
    the next one."""
    await start(dut)
    rng = random.Random(1)
    await send(dut, random_packet(rng), range(17))
    await idle(dut, 1)
    packet = random_packet(rng)
    check(packet, await send(dut, packet))
