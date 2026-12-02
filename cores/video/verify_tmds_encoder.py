"""Tests for the TMDS encoder (`tmds_encoder`), against the DVI 1.0
specification's encoding algorithm (`tmds.encode`).

The encoder's output depends on the running disparity as well as its input,
so the tests check whole sequences of characters, starting each from a
control period, which resets the disparity to 0.
"""

from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

from cores.video.tmds import CONTROL_TOKENS, decode, encode

if TYPE_CHECKING:
    from tmds_encoder import TmdsEncoder as DUT

#: A character's input: `("video", byte)` or `("control", C1C0)`
Character = tuple[str, int]


async def start(dut: "DUT"):
    cocotb.start_soon(Clock(dut.tmds_clock, 2, unit="ns").start(start_high=False))
    dut.video_data.value = 0
    dut.control_data.value = 0
    dut.video_data_enable.value = 0
    await FallingEdge(dut.tmds_clock)


async def send(dut: "DUT", characters: list[Character]) -> list[int]:
    """Encode each character in turn, and return what the encoder output."""
    output = []
    for kind, value in characters:
        dut.video_data_enable.value = kind == "video"
        if kind == "video":
            dut.video_data.value = value
        else:
            dut.control_data.value = value
        await RisingEdge(dut.tmds_clock)
        await FallingEdge(dut.tmds_clock)
        output.append(int(dut.output_signal.value))
    return output


def reference(characters: list[Character]) -> list[int]:
    """What the DVI spec says the characters encode to. Starts from a
    disparity of 0, so `characters` should start with a control period."""
    count = 0
    expected = []
    for kind, value in characters:
        if kind == "video":
            character, count = encode(value, count)
        else:
            character, count = CONTROL_TOKENS[value], 0
        expected.append(character)
    return expected


@cocotb.test()
async def verify_known_sequence(dut: "DUT"):
    """A short sequence worked through the spec's flowchart by hand."""
    await start(dut)
    sent = await send(dut, [
        ("control", 0b00),
        # Cnt = 0: 0x00 is XOR encoded, and sent as is, with 2 ones.
        ("video", 0x00),
        # Cnt = -8: q_m is all ones, which balances it again.
        ("video", 0x01),
        ("video", 0xD5),
        ("video", 0x0F),
        # Cnt = -2, and q_m (0xFA, XNOR encoded) has more ones than zeros,
        # so it's sent as is, bringing Cnt back to 0.
        ("video", 0xF0),
        ("video", 0xE1),
    ])
    assert sent[1:] == [
        0b0100000000,
        0b0111111111,
        0b1011100110,
        0b0100000101,
        0b0011111010,
        0b0101011111,
    ]


@cocotb.test()
async def verify_control_tokens(dut: "DUT"):
    """Each pair of control bits has its own token, whatever the video data."""
    await start(dut)
    for control, token in CONTROL_TOKENS.items():
        dut.video_data.value = 0xA5
        assert await send(dut, [("control", control)]) == [token]


@cocotb.test()
async def verify_control_resets_disparity(dut: "DUT"):
    """0xFF from a disparity of 0 is sent with 1 one. After a control
    period, the disparity is 0 again, so it's sent the same way."""
    await start(dut)
    sent = await send(dut, [("control", 0b00), ("video", 0xFF), ("control", 0b00), ("video", 0xFF)])
    assert sent == [CONTROL_TOKENS[0b00], 0b1000000000, CONTROL_TOKENS[0b00], 0b1000000000]


#: Bytes whose characters differ for each disparity the encoder can reach, so
#: sending them after a byte shows the disparity that byte left behind
PROBE = [0x17, 0x7B, 0x16, 0xBD]


@cocotb.test()
async def verify_every_byte_at_every_disparity(dut: "DUT"):
    """Every byte, from every disparity the encoder can reach (Cnt from -8 to
    8), checking both its character and the disparity it leaves. Each case
    starts with a control period, then a byte that takes Cnt from 0 to the
    disparity, then the byte under test, then `PROBE`."""
    reach = {}
    for value in range(256):
        _, count = encode(value, 0)
        reach.setdefault(count, value)
    assert sorted(reach) == list(range(-8, 9, 2))
    probes = {count: tuple(reference([("control", 0b00), ("video", prefix)] + [("video", p) for p in PROBE]))
              for count, prefix in reach.items()}
    assert len(set(probes.values())) == len(reach), "PROBE doesn't tell every disparity apart"

    await start(dut)
    case_length = 3 + len(PROBE)
    for count, prefix in sorted(reach.items()):
        characters: list[Character] = []
        for value in range(256):
            characters += [("control", 0b00), ("video", prefix), ("video", value)]
            characters += [("video", p) for p in PROBE]
        sent = await send(dut, characters)
        expected = reference(characters)
        for start_index in range(0, len(characters), case_length):
            value = characters[start_index + 2][1]
            case = slice(start_index, start_index + case_length)
            assert sent[case] == expected[case], (
                f"{value:#04x} at Cnt = {count}: sent {[f'{c:#012b}' for c in sent[case]]}, "
                f"expected {[f'{c:#012b}' for c in expected[case]]}"
            )
            assert decode(sent[start_index + 2]) == ("video", value)
