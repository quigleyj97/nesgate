"""Test harness for the USB host core.

- `Transmission` is a stretch of time the DUT drives the line, recorded clock
  by clock, which `usb.py` decodes.
- `Bus` is the line between the DUT and a device: each clock, it resolves
  what the DUT and the device drive (or the device's pull-up, or the host's
  pull-downs) into the DUT's `dp_in` and `dn_in`, and records each of the
  DUT's transmissions.
- `Gamepad` is a low-speed HID gamepad on that line, which answers the host
  the way chapters 8 and 9 of the USB 2.0 specification ask a device to, and
  checks the host's packets and timing as it goes.
"""

import os
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import cocotb
from cocotb.triggers import FallingEdge

from . import usb
from .usb import EOP, SE0, J, K, Pid

SE1 = "SE1"


def clock_frequency() -> int:
    """The DUT's `clock_frequency` generic"""
    return int(os.environ.get("GENERIC_clock_frequency", "42857143"))


def clocks_per_bit() -> float:
    return clock_frequency() / usb.BIT_RATE


def line_state(dp: int, dn: int) -> str:
    return {(0, 1): J, (1, 0): K, (0, 0): SE0, (1, 1): SE1}[(dp, dn)]


@dataclass
class Transmission:
    """What the DUT drove from clock `start` until it let go at `end`"""

    start: int
    #: Each line state and how many clocks it lasted
    runs: list[list[Any]] = field(default_factory=list)
    end: int = 0

    def add(self, state: str):
        if self.runs and self.runs[-1][0] == state:
            self.runs[-1][1] += 1
        else:
            self.runs.append([state, 1])

    def states(self, bit: float) -> tuple[list[str], float]:
        """One state per bit time, and the worst timing error, in clocks"""
        return usb.runs_to_bits([(state, clocks) for state, clocks in self.runs], bit)

    @property
    def is_reset(self) -> bool:
        """A bus reset: SE0 alone, for longer than any EOP"""
        return len(self.runs) == 1 and self.runs[0][0] == SE0 and self.runs[0][1] > 4 * clocks_per_bit()

    def is_keep_alive(self, bit: float) -> bool:
        return self.states(bit)[0] == EOP


class Bus:
    """The line between the DUT and a device. Drive the DUT's `clock` before
    making one."""

    def __init__(self, dut: Any, device: "Gamepad"):
        self.dut = dut
        self.device = device
        self.clock = 0
        self.transmissions: list[Transmission] = []
        #: Clocks when the DUT and the device both drove the line
        self.contentions = 0
        self._current: Transmission | None = None
        self._inputs: tuple[int, int] | None = None
        cocotb.start_soon(self._run())

    async def _run(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.clock)
            self.clock += 1
            host = None
            if int(dut.output_enable.value):
                host = line_state(int(dut.dp_out.value), int(dut.dn_out.value))
            device = self.device.drive(self.clock)
            if host is not None and device is not None:
                self.contentions += 1
            if host is not None:
                line = host
            elif device is not None:
                line = device
            else:
                line = self.device.idle_state()
            inputs = usb.LEVELS[line] if line != SE1 else (1, 1)
            if inputs != self._inputs:
                dut.dp_in.value = inputs[0]
                dut.dn_in.value = inputs[1]
                self._inputs = inputs

            if host is not None:
                if self._current is None:
                    self._current = Transmission(self.clock)
                self._current.add(host)
            elif self._current is not None:
                transmission = self._current
                transmission.end = self.clock
                self._current = None
                self.transmissions.append(transmission)
                self.device.host_sent(transmission)

    def packets(self) -> list[tuple[Transmission, usb.Packet]]:
        """The DUT's packets so far, without keep-alives and resets"""
        bit = clocks_per_bit()
        out = []
        for transmission in self.transmissions:
            if transmission.is_reset or transmission.is_keep_alive(bit):
                continue
            out.append((transmission, usb.decode(transmission.states(bit)[0])))
        return out


# The descriptors of a DragonRise SNES-style gamepad (0079:0011), as a real
# one reports them
#: 18 bytes: USB 1.0, 8-byte endpoint 0, ID 0079:0011, one configuration
DEVICE_DESCRIPTOR = bytes.fromhex("12 01 00 01 00 00 00 08 79 00 11 00 06 01 00 02 00 01")
#: 34 bytes: the configuration, a HID interface, its HID descriptor (a 101-byte
#: report descriptor) and its interrupt IN endpoint 1 (8 bytes, every 10 ms)
CONFIGURATION_DESCRIPTOR = bytes.fromhex(
    "09 02 22 00 01 01 00 80 32"
    "09 04 00 00 01 03 00 00 00"
    "09 21 10 01 21 01 22 65 00"
    "07 05 81 03 08 00 0a"
)
#: An 8-byte report. The contents don't really matter but they come from a real device
REPORT_DESCRIPTOR = bytes.fromhex(
    "05 01 09 04 a1 01 a1 02"
    "75 08 95 05 15 00 26 ff 00 35 00 46 ff 00 09 30 09 30 09 30 09 30 09 31 81 02"
    "75 04 95 01 25 07 46 3b 01 65 14 09 00 81 42"
    "65 00 75 01 95 0a 25 01 45 01 05 09 19 01 29 0a 81 02"
    "06 00 ff 75 01 95 0a 25 01 45 01 09 01 81 02 c0"
    "a1 02 75 08 95 04 46 ff 00 26 ff 00 09 02 91 02 c0 c0"
)
NEUTRAL_REPORT = bytes.fromhex("017f7f7f7f0f0000")


@dataclass
class Control:
    """A control transfer in progress on endpoint 0"""

    setup: bytes
    #: The data stage's packets, for a request with data for the host
    chunks: list[bytes] | None
    chunk: int = 0
    toggle: int = 1
    stall: bool = False


class Gamepad:
    """A low-speed gamepad on the `Bus`, with an interrupt IN endpoint 1. It
    sends the reports in `reports`, one per `IN`, and `NAK`s while there are
    none. Problems with the host's packets go in `violations`."""

    def __init__(self, skew: float = 1.0):
        #: The host's bit time, and this device's
        self.host_bit = clocks_per_bit()
        self.bit = self.host_bit * skew
        self.attached = False
        self.full_speed = False
        #: Answer nothing at all
        self.silent = False
        #: Stall `SET_IDLE`
        self.stall_set_idle = False
        #: Miss this many of the host's `ACK`s of reports
        self.miss_acks = 0
        #: Send this many reports with a broken CRC
        self.corrupt_reports = 0
        #: Bit times between the end of the host's packet and the start of
        #: this device's answer
        self.response_delay = 4

        self.address = 0
        self.configuration = 0
        self.idle_rate: int | None = None
        self.control: Control | None = None
        self.report_toggle = 0
        self.reports: deque[bytes] = deque()
        #: Each setup packet the device took: (its address then, the packet)
        self.requests: list[tuple[int, bytes]] = []
        #: The reports the host has acknowledged, in order
        self.delivered: list[bytes] = []
        self.resets: list[Transmission] = []
        self.keep_alives: list[int] = []
        #: The bit times from the end of each of this device's data packets
        #: (its EOP's SE0) to the start of the host's `ACK`
        self.ack_gaps: list[float] = []
        self.violations: list[str] = []

        #: The transmission in progress: its start clock and states
        self._transmit: tuple[float, list[str]] | None = None
        self._last_sent_end = 0.0
        #: What the device waits for next: ("data", token) after `SETUP` or
        #: `OUT`, or ("ack", what) after sending data
        self._waiting: tuple[str, Any] | None = None

    # region Line
    def idle_state(self) -> str:
        if not self.attached:
            return SE0
        return K if self.full_speed else J

    def drive(self, clock: int) -> str | None:
        if self._transmit is None or not self.attached:
            return None
        start, states = self._transmit
        if clock < start:
            return None
        index = int((clock - start) // self.bit)
        if index >= len(states):
            self._transmit = None
            return None
        return states[index]

    def _send(self, bits: list[int], after: int, corrupt: bool = False):
        if corrupt:
            # Flip the CRC's last bit
            bits = bits[:-1] + [bits[-1] ^ 1]
        states = usb.wire(bits)
        start = after + self.response_delay * self.bit
        self._transmit = (start, states)
        # Where the EOP's SE0 ends: the start of its J
        self._last_sent_end = start + (len(states) - 1) * self.bit
    # endregion

    def host_sent(self, transmission: Transmission):
        if not self.attached or self.full_speed:
            return
        if transmission.is_reset:
            self.resets.append(transmission)
            self.address = 0
            self.configuration = 0
            self.control = None
            self.report_toggle = 0
            self._waiting = None
            return
        states, error = transmission.states(self.host_bit)
        if error > 1.0001:
            self.violations.append(f"bit timing off by {error:.2f} clocks at {transmission.start}")
        if states == EOP:
            self.keep_alives.append(transmission.start)
            return
        try:
            packet = usb.decode(states)
        except usb.DecodeError as error:
            self.violations.append(f"undecodable packet at {transmission.start}: {error}")
            return
        if not packet.ok:
            self.violations.append(f"bad packet at {transmission.start}: {packet}")
            return
        self._receive(packet, transmission)

    def _receive(self, packet: usb.Packet, transmission: Transmission):
        waiting = self._waiting
        self._waiting = None
        if waiting is not None and waiting[0] == "ack":
            if packet.pid == Pid.ACK:
                if waiting[1] == "corrupt":
                    self.violations.append(f"host acknowledged a broken packet at {transmission.start}")
                    return
                self.ack_gaps.append((transmission.start - self._last_sent_end) / self.host_bit)
                self._acknowledged(waiting[1])
                return
            # No ACK: the host didn't take the packet
        elif waiting is not None and waiting[0] == "data":
            if packet.pid in usb.DATA:
                self._data(waiting[1], packet, transmission)
                return
            self.violations.append(f"no data packet after {waiting[1]} at {transmission.start}")

        if packet.pid not in usb.TOKENS:
            self.violations.append(f"unexpected {Pid(packet.pid).name} at {transmission.start}")
            return
        if packet.address != self.address or self.silent:
            return
        if packet.pid in (Pid.SETUP, Pid.OUT):
            self._waiting = ("data", packet)
        else:
            self._in(packet.endpoint, transmission.end)

    def _data(self, token: usb.Packet, packet: usb.Packet, transmission: Transmission):
        if token.endpoint != 0:
            self.violations.append(f"data for endpoint {token.endpoint}")
            return
        if token.pid == Pid.SETUP:
            if packet.pid != Pid.DATA0 or len(packet.data) != 8:
                self.violations.append(f"bad setup packet {packet}")
                return
            self._send(usb.handshake(Pid.ACK), transmission.end)
            self._setup(packet.data)
        else:
            # The status stage of a request with data for the host
            control = self.control
            if control is None or control.chunks is None or packet.pid != Pid.DATA1 or packet.data:
                self.violations.append(f"unexpected OUT data {packet} during {control}")
                self._send(usb.handshake(Pid.STALL), transmission.end)
                return
            self._send(usb.handshake(Pid.ACK), transmission.end)
            self.control = None

    def _setup(self, setup: bytes):
        self.requests.append((self.address, setup))
        request_type, request, value, length = setup[0], setup[1], setup[2] | setup[3] << 8, setup[6] | setup[7] << 8
        chunks = None
        stall = False
        if request_type in (0x80, 0x81) and request == 6:
            descriptor = {0x01: DEVICE_DESCRIPTOR, 0x02: CONFIGURATION_DESCRIPTOR, 0x22: REPORT_DESCRIPTOR}.get(
                value >> 8, b""
            )[:length]
            chunks = [descriptor[i:i + 8] for i in range(0, len(descriptor), 8)]
            if len(descriptor) % 8 == 0 and len(descriptor) < length:
                chunks.append(b"")
        elif request_type == 0x21 and request == 0x0A:
            stall = self.stall_set_idle
        elif not (request_type == 0 and request in (5, 9)):
            stall = True
        self.control = Control(setup, chunks, stall=stall)

    def _in(self, endpoint: int, after: int):
        if endpoint == 0:
            control = self.control
            if control is None:
                self._send(usb.handshake(Pid.STALL), after)
            elif control.chunks is not None:
                if control.chunk < len(control.chunks):
                    pid = Pid.DATA1 if control.toggle else Pid.DATA0
                    self._send(usb.data_packet(pid, control.chunks[control.chunk]), after)
                    self._waiting = ("ack", "control data")
                else:
                    self._send(usb.handshake(Pid.NAK), after)
            elif control.stall:
                self._send(usb.handshake(Pid.STALL), after)
                self.control = None
            else:
                self._send(usb.data_packet(Pid.DATA1, b""), after)
                self._waiting = ("ack", "control status")
        elif endpoint == 1 and self.configuration:
            if not self.reports:
                self._send(usb.handshake(Pid.NAK), after)
                return
            pid = Pid.DATA1 if self.report_toggle else Pid.DATA0
            if self.corrupt_reports:
                self.corrupt_reports -= 1
                self._send(usb.data_packet(pid, self.reports[0]), after, corrupt=True)
                self._waiting = ("ack", "corrupt")
            else:
                self._send(usb.data_packet(pid, self.reports[0]), after)
                self._waiting = ("ack", "report")
        else:
            self._send(usb.handshake(Pid.STALL), after)

    def _acknowledged(self, what: str):
        if what == "control data":
            assert self.control is not None
            self.control.chunk += 1
            self.control.toggle ^= 1
        elif what == "control status":
            control = self.control
            assert control is not None
            request, value = control.setup[1], control.setup[2]
            if control.setup[0] == 0 and request == 5:
                self.address = value
            elif control.setup[0] == 0 and request == 9:
                self.configuration = value
            elif control.setup[0] == 0x21 and request == 0x0A:
                self.idle_rate = control.setup[3]
            self.control = None
        elif what == "report":
            if self.miss_acks:
                # As if the ACK never arrived: the report goes again, with
                # the same toggle
                self.miss_acks -= 1
                return
            self.delivered.append(self.reports.popleft())
            self.report_toggle ^= 1
