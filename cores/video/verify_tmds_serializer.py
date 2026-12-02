"""Tests for the TMDS serializer (`tmds_serializer`).

It sends each 10-bit character bit 0 first, one bit per bit clock, on a
differential pair. Characters start on the 1st, 11th, 21st, ... rising edge
of the bit clock, which is when the serializer latches its input.
"""

import random
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

if TYPE_CHECKING:
    from tmds_serializer import TmdsSerializer as DUT


@cocotb.test()
async def verify_serial_stream(dut: "DUT"):
    """Random characters come out whole and in order, even though the input
    changes to the next one right after each is latched."""
    rng = random.Random(0)
    words = [rng.randrange(1 << 10) for _ in range(64)]
    cocotb.start_soon(Clock(dut.bit_clock, 2, unit="ns").start(start_high=False))
    dut.tmds_word.value = words[0]

    bits = []
    for edge in range(1, 10 * len(words) + 1):
        await RisingEdge(dut.bit_clock)
        await FallingEdge(dut.bit_clock)
        pair = int(dut.differential_output.value)
        positive, negative = pair & 1, pair >> 1
        assert positive != negative, f"Pair isn't differential after edge {edge}"
        bits.append(positive)
        # Edge 10j + 1 latched word j: offer the next one straight away
        if edge % 10 == 1 and edge // 10 + 1 < len(words):
            dut.tmds_word.value = words[edge // 10 + 1]

    sent = [sum(bit << i for i, bit in enumerate(bits[start:start + 10])) for start in range(0, len(bits), 10)]
    assert sent == words
