"""Tests for the low-speed USB transmitter (`usb_transmitter`).

The `test` script builds it at 12 MHz (8 clocks a bit) and at the ULX3S
target's metaclock (28 4/7 clocks a bit). The tests decode what it puts on
the line with `usb.py`, the USB 2.0 specification's encoding, and check:

- Each packet's line states, bit time by bit time, are exactly the
  specification's: SYNC, the PID byte, the token's fields and CRC5 or the
  data and its CRC16, bit stuffing (even just before the EOP), NRZI, and the
  EOP. Known packets come out as their well-known bytes (a `SETUP` to address
  0 is `2D 00 10`).
- A keep-alive is an EOP alone: SE0 for 2 bit times, then J for 1.
- Every change of the line is within a clock of a whole number of bit times
  after the packet's start, and `bit_tick` comes every 1.5 MHz on average.
- The line is let go between packets, `busy` covers each one, and `done`
  pulses once as it ends.
"""

import math
import random
from itertools import pairwise
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

from . import usb
from .harness import Transmission, clocks_per_bit, line_state
from .usb import EOP, Pid

if TYPE_CHECKING:
    from usb_transmitter import UsbTransmitter as DUT


class Recorder:
    """Records each transmission, `bit_tick`'s pulses and `done`'s, and
    serves the data bytes the DUT asks for"""

    def __init__(self, dut: "DUT"):
        self.clock = 0
        self.transmissions: list[Transmission] = []
        self.ticks: list[int] = []
        self.dones: list[int] = []
        self.busy_clocks: list[int] = []
        self.data = b""
        self._current: Transmission | None = None
        cocotb.start_soon(self._run(dut))

    async def _run(self, dut: "DUT"):
        while True:
            await FallingEdge(dut.clock)
            self.clock += 1
            index = int(dut.data_index.value)
            dut.data_byte.value = self.data[index] if index < len(self.data) else 0
            if int(dut.bit_tick.value):
                self.ticks.append(self.clock)
            if int(dut.done.value):
                self.dones.append(self.clock)
            if int(dut.busy.value):
                self.busy_clocks.append(self.clock)
            if int(dut.output_enable.value):
                if self._current is None:
                    self._current = Transmission(self.clock)
                self._current.add(line_state(int(dut.dp_out.value), int(dut.dn_out.value)))
            elif self._current is not None:
                self._current.end = self.clock
                self.transmissions.append(self._current)
                self._current = None


async def setup(dut: "DUT") -> Recorder:
    Clock(dut.clock, 10, unit="ns").start()
    dut.send.value = 0
    dut.send_keep_alive.value = 0
    dut.pid.value = 0
    dut.address.value = 0
    dut.endpoint.value = 0
    dut.data_length.value = 0
    dut.data_byte.value = 0
    recorder = Recorder(dut)
    for _ in range(4):
        await RisingEdge(dut.clock)
    return recorder


async def transmit(dut: "DUT", recorder: Recorder, pid: Pid, address: int = 0, endpoint: int = 0,
                   data: bytes = b"", keep_alive: bool = False) -> Transmission:
    """Send one packet (or a keep-alive), and return what went on the line"""
    count = len(recorder.transmissions)
    recorder.data = data
    await FallingEdge(dut.clock)
    dut.pid.value = int(pid)
    dut.address.value = address
    dut.endpoint.value = endpoint
    dut.data_length.value = len(data)
    if keep_alive:
        dut.send_keep_alive.value = 1
    else:
        dut.send.value = 1
    await FallingEdge(dut.clock)
    dut.send.value = 0
    dut.send_keep_alive.value = 0
    limit = recorder.clock + int(200 * clocks_per_bit())
    while len(recorder.transmissions) == count:
        assert recorder.clock < limit, "the transmission didn't end"
        await FallingEdge(dut.clock)
    return recorder.transmissions[-1]


def states(transmission: Transmission) -> list[str]:
    result, error = transmission.states(clocks_per_bit())
    assert error <= 1.0001, f"a change of the line was {error:.2f} clocks off its bit time"
    return result


@cocotb.test()
async def test_tokens(dut: "DUT"):
    """Tokens: the PID, address, endpoint and CRC5, as the specification
    encodes them"""
    recorder = await setup(dut)
    transmission = await transmit(dut, recorder, Pid.SETUP, 0, 0)
    assert usb.bytes_of(usb.token(Pid.SETUP, 0, 0)) == bytes.fromhex("2d 00 10")
    assert states(transmission) == usb.wire(usb.token(Pid.SETUP, 0, 0))

    rng = random.Random(1)
    cases = [(Pid.IN, 1, 1), (Pid.OUT, 0x7F, 0xF), (Pid.IN, 0x15, 0xE)]
    cases += [(rng.choice(usb.TOKENS), rng.randrange(128), rng.randrange(16)) for _ in range(6)]
    for pid, address, endpoint in cases:
        transmission = await transmit(dut, recorder, pid, address, endpoint)
        assert states(transmission) == usb.wire(usb.token(pid, address, endpoint)), (pid, address, endpoint)
        packet = usb.decode(states(transmission))
        assert packet.ok and (packet.pid, packet.address, packet.endpoint) == (pid, address, endpoint)


@cocotb.test()
async def test_data(dut: "DUT"):
    """Data packets of every length: the data and its CRC16"""
    recorder = await setup(dut)
    setup_packet = bytes.fromhex("80 06 00 01 00 00 40 00")
    transmission = await transmit(dut, recorder, Pid.DATA0, data=setup_packet)
    assert usb.decode(states(transmission)).body == setup_packet + bytes.fromhex("dd 94")

    transmission = await transmit(dut, recorder, Pid.DATA1)
    assert usb.bytes_of(usb.data_packet(Pid.DATA1, b"")) == bytes.fromhex("4b 00 00")
    assert states(transmission) == usb.wire(usb.data_packet(Pid.DATA1, b""))

    rng = random.Random(2)
    for length in range(9):
        for pid in usb.DATA:
            data = bytes(rng.randrange(256) for _ in range(length))
            transmission = await transmit(dut, recorder, pid, data=data)
            assert states(transmission) == usb.wire(usb.data_packet(pid, data)), (pid, data.hex())


@cocotb.test()
async def test_bit_stuffing(dut: "DUT"):
    """Long runs of ones get stuffed zeros, even right before the EOP"""
    recorder = await setup(dut)
    for data in (bytes([0xFF] * 8), bytes([0x7F, 0xFE] * 4), bytes([0x3F]) * 3):
        transmission = await transmit(dut, recorder, Pid.DATA0, data=data)
        assert states(transmission) == usb.wire(usb.data_packet(Pid.DATA0, data)), data.hex()

    # Find data whose packet ends in six ones, so that a stuffed zero comes
    # between the CRC and the EOP
    rng = random.Random(3)
    found = 0
    while found < 3:
        data = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 9)))
        bits = usb.SYNC + usb.data_packet(Pid.DATA1, data)
        if usb.stuff(bits)[-7:] != [1] * 6 + [0]:
            continue
        found += 1
        transmission = await transmit(dut, recorder, Pid.DATA1, data=data)
        assert states(transmission) == usb.wire(usb.data_packet(Pid.DATA1, data)), data.hex()


@cocotb.test()
async def test_handshakes(dut: "DUT"):
    recorder = await setup(dut)
    for pid in usb.HANDSHAKES:
        transmission = await transmit(dut, recorder, pid)
        assert states(transmission) == usb.wire(usb.handshake(pid))


@cocotb.test()
async def test_keep_alive(dut: "DUT"):
    """A keep-alive is an EOP alone"""
    recorder = await setup(dut)
    transmission = await transmit(dut, recorder, Pid.ACK, keep_alive=True)
    assert states(transmission) == EOP


@cocotb.test()
async def test_bit_rate(dut: "DUT"):
    """`bit_tick` comes every bit time: a whole number of clocks, rounded
    down or up, and exactly the bit rate on average"""
    recorder = await setup(dut)
    for _ in range(int(500 * clocks_per_bit())):
        await FallingEdge(dut.clock)
    ticks = recorder.ticks
    bit = clocks_per_bit()
    gaps = {b - a for a, b in pairwise(ticks)}
    assert gaps <= {math.floor(bit), math.ceil(bit)}, gaps
    average = (ticks[-1] - ticks[0]) / (len(ticks) - 1)
    assert abs(average - bit) <= 1 / (len(ticks) - 1), (average, bit)


@cocotb.test()
async def test_handshaking(dut: "DUT"):
    """The line is only driven during a packet, `busy` covers it, `done`
    pulses once as it's let go, and `send` while busy is ignored"""
    recorder = await setup(dut)
    count = len(recorder.transmissions)
    await FallingEdge(dut.clock)
    dut.pid.value = int(Pid.NAK)
    dut.send.value = 1
    await FallingEdge(dut.clock)
    dut.pid.value = int(Pid.ACK)
    for _ in range(int(3 * clocks_per_bit())):
        # Held high while busy: ignored
        await FallingEdge(dut.clock)
    dut.send.value = 0
    while int(dut.busy.value):
        await FallingEdge(dut.clock)
    for _ in range(int(40 * clocks_per_bit())):
        await FallingEdge(dut.clock)
    assert len(recorder.transmissions) == count + 1
    transmission = recorder.transmissions[-1]
    assert states(transmission) == usb.wire(usb.handshake(Pid.NAK))
    assert recorder.dones == [transmission.end]
    busy = recorder.busy_clocks
    assert busy == list(range(busy[0], busy[-1] + 1))
    assert busy[0] < transmission.start and busy[-1] >= transmission.end - 1
    assert int(dut.output_enable.value) == 0
