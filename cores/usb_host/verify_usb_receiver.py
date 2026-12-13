"""Tests for the low-speed USB receiver (`usb_receiver`).

The `test` script builds it at 12 MHz (8 clocks a bit) and at the ULX3S
target's metaclock (28 4/7 clocks a bit). The tests drive the line with
packets that `usb.py` encodes as the USB 2.0 specification does, and check:

- Data packets of every length come out byte by byte, without their CRC, and
  end with the right PID and length, as OK; handshakes too.
- A device whose clock is 1.5% fast or slow (low speed's tolerance), or
  whose D+ and D- change a little apart (so the line passes through SE0 or
  SE1), is still read right.
- Packets that are wrong end as not OK: a bad CRC, a stuffing error, bad PID
  check bits, a token, too many bytes, or a bit too many. The packet after
  each one is read right.
- Nothing is read while `enable` is low, and `line_state` follows the pins.
"""

import math
import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

from . import usb
from .harness import clocks_per_bit
from .usb import EOP, SE0, J, K, Pid

if TYPE_CHECKING:
    from usb_receiver import UsbReceiver as DUT

#: Where in the clock each packet starts
phases = random.Random(0)


@dataclass
class Received:
    pid: int
    ok: bool
    length: int
    data: bytes


class Recorder:
    """Records each packet's end, with the bytes that came out before it"""

    def __init__(self, dut: "DUT"):
        self.packets: list[Received] = []
        self._bytes: list[tuple[int, int]] = []
        cocotb.start_soon(self._run(dut))

    async def _run(self, dut: "DUT"):
        while True:
            await FallingEdge(dut.clock)
            if int(dut.byte_valid.value):
                self._bytes.append((int(dut.byte_index.value), int(dut.byte_data.value)))
            if int(dut.packet_end.value):
                indices = [index for index, _ in self._bytes]
                assert indices == list(range(len(indices))), indices
                self.packets.append(Received(
                    int(dut.packet_pid.value), bool(int(dut.packet_ok.value)), int(dut.packet_length.value),
                    bytes(value for _, value in self._bytes),
                ))
                self._bytes = []


async def setup(dut: "DUT") -> Recorder:
    Clock(dut.clock, 10, unit="ns").start()
    dut.enable.value = 1
    dut.dp_in.value = 0
    dut.dn_in.value = 1
    recorder = Recorder(dut)
    for _ in range(8):
        await RisingEdge(dut.clock)
    return recorder


async def drive(dut: "DUT", states: list[str], skew: float = 1.0, lag: int = 0):
    """Drive line states, one per bit time of a device whose clock is
    `skew` times slow, from a random point in the clock, with D+ `lag`
    clocks behind D-. The line is idle J for a while before and after."""
    bit = clocks_per_bit() * skew
    states = [J] * 4 + states + [J] * 12
    offset = phases.random()
    history: list[tuple[int, int]] = []
    clock = 0
    while True:
        index = math.floor((clock + offset) / bit)
        if index >= len(states):
            break
        history.append(usb.LEVELS[states[index]])
        dp = history[max(0, len(history) - 1 - lag)][0]
        dn = history[-1][1]
        await FallingEdge(dut.clock)
        dut.dp_in.value = dp
        dut.dn_in.value = dn
        clock += 1


async def receive(dut: "DUT", recorder: Recorder, states: list[str], **kwargs) -> Received:
    count = len(recorder.packets)
    await drive(dut, states, **kwargs)
    assert len(recorder.packets) == count + 1, recorder.packets[count:]
    return recorder.packets[-1]


async def check_data(dut: "DUT", recorder: Recorder, pid: Pid, data: bytes, **kwargs):
    packet = await receive(dut, recorder, usb.wire(usb.data_packet(pid, data)), **kwargs)
    assert packet == Received(pid, True, len(data), data), (packet, data.hex())


@cocotb.test()
async def test_data_packets(dut: "DUT"):
    """Every length of data packet, both toggles"""
    recorder = await setup(dut)
    rng = random.Random(1)
    for length in range(9):
        for pid in usb.DATA:
            await check_data(dut, recorder, pid, bytes(rng.randrange(256) for _ in range(length)))


@cocotb.test()
async def test_handshakes(dut: "DUT"):
    recorder = await setup(dut)
    for pid in usb.HANDSHAKES:
        packet = await receive(dut, recorder, usb.wire(usb.handshake(pid)))
        assert packet == Received(pid, True, 0, b"")


@cocotb.test()
async def test_bit_stuffing(dut: "DUT"):
    """Runs of ones, with their stuffed zeros dropped"""
    recorder = await setup(dut)
    for data in (bytes([0xFF] * 8), bytes([0x7F, 0xFE] * 4), bytes([0x3F]) * 3, b"\x00" * 8):
        await check_data(dut, recorder, Pid.DATA0, data)


@cocotb.test()
async def test_device_clock(dut: "DUT"):
    """A device clock 1.5% slow or fast"""
    recorder = await setup(dut)
    rng = random.Random(2)
    for skew in (1.015, 0.985):
        for _ in range(4):
            data = bytes(rng.choice((0x00, 0xFF, rng.randrange(256))) for _ in range(8))
            await check_data(dut, recorder, Pid.DATA1, data, skew=skew)


@cocotb.test()
async def test_line_skew(dut: "DUT"):
    """D+ changing an eighth of a bit after D-, so each change passes
    through SE0 or SE1"""
    recorder = await setup(dut)
    lag = max(1, int(clocks_per_bit() / 8))
    rng = random.Random(3)
    for _ in range(4):
        data = bytes(rng.randrange(256) for _ in range(rng.randrange(9)))
        await check_data(dut, recorder, Pid.DATA0, data, lag=lag)


@cocotb.test()
async def test_errors(dut: "DUT"):
    """Wrong packets end as not OK, and the next one is read right"""
    recorder = await setup(dut)
    data = bytes.fromhex("01 7f 7f 00 ff 1f 20 00")
    good = usb.data_packet(Pid.DATA0, data)

    bad_crc = good[:-1] + [good[-1] ^ 1]
    # Seven ones in a row, with no stuffed zero
    stuffing_error = usb.nrzi(usb.SYNC + usb.pid_bits(Pid.DATA1) + [1] * 7 + [0] * 25) + EOP
    bad_check = usb.bits_of([0x33]) + good[8:]
    token = usb.token(Pid.IN, 1, 1)
    too_long = usb.data_packet(Pid.DATA1, bytes(9))
    extra_bit = good + [0]
    cases = [
        usb.wire(bad_crc), stuffing_error, usb.wire(bad_check), usb.wire(token), usb.wire(too_long),
        usb.wire(extra_bit),
    ]
    for case in cases:
        packet = await receive(dut, recorder, case)
        assert not packet.ok, packet
        await check_data(dut, recorder, Pid.DATA0, data)


@cocotb.test()
async def test_disabled(dut: "DUT"):
    """Nothing is read while `enable` is low"""
    recorder = await setup(dut)
    count = len(recorder.packets)
    dut.enable.value = 0
    await drive(dut, usb.wire(usb.handshake(Pid.ACK)))
    assert len(recorder.packets) == count
    assert int(dut.active.value) == 0
    dut.enable.value = 1
    await check_data(dut, recorder, Pid.DATA1, b"\x12")


@cocotb.test()
async def test_line_state(dut: "DUT"):
    """`line_state` is (D+, D-), two clocks after the pins"""
    await setup(dut)
    for state in (J, K, SE0, J):
        await FallingEdge(dut.clock)
        dut.dp_in.value, dut.dn_in.value = usb.LEVELS[state]
        for _ in range(3):
            await FallingEdge(dut.clock)
        assert tuple(int(bit) for bit in str(dut.line_state.value)) == usb.LEVELS[state]
