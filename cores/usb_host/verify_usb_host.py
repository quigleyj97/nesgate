"""Tests for the USB host (`usb_host`).

The `test` script builds it with short frames (4 kHz, 375 bit times) and
short waits, to keep the simulation quick, at 12 MHz (8 clocks a bit), and
once at the ULX3S target's metaclock. A `harness.Gamepad` (a model of a
DragonRise SNES-style gamepad that follows the USB 2.0 specification) sits
on the line, checks every packet the host sends and its timing, and answers.
The tests check what the host is for:

- It leaves the line alone until a low-speed device has been there
  `attach_frames` whole frames (and leaves a full-speed one alone), then
  resets it for `reset_frames` frames, and waits `recovery_frames` frames
  before its first request.
- It makes the documented requests, in order, so the gamepad ends up at
  address 1, configured, with its idle rate set, and then polls its
  endpoint 1 every `poll_frames` frames, with a keep-alive at the start of
  every frame from the reset on.
- Each report the gamepad sends comes out on `report_data` once, even when
  the gamepad misses the host's `ACK` and sends it again, and a report with
  a broken CRC doesn't come out (or get an `ACK`).
- A gamepad that stalls `SET_IDLE`, or whose clock is 1.5% fast or slow, works.
- A gamepad that stops answering, or is unplugged, is dropped (`connected`
  goes low), and is reset and enumerated again once it's back.
- An answer that starts more than 17 bit times after the host's packet has
  timed out (the limit is between 16 and 18).
- The host's `ACK`s start 2 to 7.5 bit times after the data they answer, and
  it never drives the line while the gamepad does.
"""

import os
from itertools import pairwise
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

from .harness import NEUTRAL_REPORT, Bus, Gamepad, clock_frequency, clocks_per_bit
from .usb import Pid

if TYPE_CHECKING:
    from usb_host import UsbHost as DUT


def generic(name: str, default: int) -> int:
    return int(os.environ.get(f"GENERIC_{name}", default))


FRAME = clock_frequency() / generic("frame_rate", 1000)
ATTACH_FRAMES = generic("attach_frames", 100)
RESET_FRAMES = generic("reset_frames", 50)
RECOVERY_FRAMES = generic("recovery_frames", 10)
REQUEST_GAP_FRAMES = generic("request_gap_frames", 3)
POLL_FRAMES = generic("poll_frames", 4)
MAX_ERRORS = generic("max_errors", 3)

#: The requests the host is documented to make: (the device's address, the
#: setup packet)
EXPECTED_REQUESTS = [
    (0, bytes.fromhex("80 06 00 01 00 00 12 00")),  # GET_DESCRIPTOR, device
    (0, bytes.fromhex("00 05 01 00 00 00 00 00")),  # SET_ADDRESS, 1
    (1, bytes.fromhex("80 06 00 01 00 00 12 00")),  # GET_DESCRIPTOR, device
    (1, bytes.fromhex("80 06 00 02 00 00 09 00")),  # GET_DESCRIPTOR, configuration
    (1, bytes.fromhex("00 09 01 00 00 00 00 00")),  # SET_CONFIGURATION, 1
    (1, bytes.fromhex("21 0a 00 00 00 00 00 00")),  # SET_IDLE, 0
    (1, bytes.fromhex("81 06 00 22 00 00 40 00")),  # GET_DESCRIPTOR, HID report
]

#: Frames enumeration can take: every request's stages (the longest has 8
#: packets of data), and the waits between them
CONNECT_FRAMES = ATTACH_FRAMES + RESET_FRAMES + RECOVERY_FRAMES + len(EXPECTED_REQUESTS) * (REQUEST_GAP_FRAMES + 12)


class Reports:
    """Records each report the DUT puts out"""

    def __init__(self, dut: "DUT"):
        self.reports: list[bytes] = []
        cocotb.start_soon(self._run(dut))

    async def _run(self, dut: "DUT"):
        while True:
            await FallingEdge(dut.clock)
            if int(dut.report_valid.value):
                data = int(dut.report_data.value).to_bytes(8, "little")
                self.reports.append(data[:int(dut.report_length.value)])


async def setup(dut: "DUT", device: Gamepad) -> tuple[Bus, Reports]:
    Clock(dut.clock, 10, unit="ns").start()
    dut.reset.value = 1
    dut.dp_in.value = 0
    dut.dn_in.value = 0
    bus = Bus(dut, device)
    reports = Reports(dut)
    await ClockCycles(dut.clock, 4)
    dut.reset.value = 0
    return bus, reports


async def run_frames(dut: "DUT", frames: float):
    await ClockCycles(dut.clock, round(frames * FRAME))


async def wait_for(dut: "DUT", condition, frames: float, what: str):
    for _ in range(round(frames * FRAME)):
        if condition():
            return
        await FallingEdge(dut.clock)
    assert condition(), f"timed out waiting for {what}"


async def connect(dut: "DUT", device: Gamepad):
    device.attached = True
    await wait_for(dut, lambda: int(dut.connected.value) == 1, CONNECT_FRAMES, "the host to connect")


def check_clean(bus: Bus, device: Gamepad):
    assert device.violations == [], device.violations
    assert bus.contentions == 0, f"{bus.contentions} clocks with both sides driving the line"
    for gap in device.ack_gaps:
        assert 2 <= gap <= 7.5, f"an ACK {gap:.2f} bit times after the data"


@cocotb.test()
async def test_waits_for_device(dut: "DUT"):
    """Nothing on the line until a low-speed device is there, and nothing for
    a full-speed one"""
    device = Gamepad()
    bus, _ = await setup(dut, device)
    await run_frames(dut, 2 * ATTACH_FRAMES + 2)
    assert bus.transmissions == []
    device.attached = True
    device.full_speed = True
    await run_frames(dut, 2 * ATTACH_FRAMES + 2)
    assert bus.transmissions == []
    assert int(dut.connected.value) == 0
    check_clean(bus, device)


@cocotb.test()
async def test_reset(dut: "DUT"):
    """The attach debounce, the reset and the reset recovery"""
    device = Gamepad()
    bus, _ = await setup(dut, device)
    await run_frames(dut, 1.3)
    attached = bus.clock
    device.attached = True
    await wait_for(dut, lambda: len(device.resets) == 1, ATTACH_FRAMES + RESET_FRAMES + 2, "a reset")
    reset = device.resets[0]
    assert ATTACH_FRAMES * FRAME <= reset.start - attached <= (ATTACH_FRAMES + 2) * FRAME
    assert abs(reset.end - reset.start - RESET_FRAMES * FRAME) <= 2

    await wait_for(dut, lambda: len(device.requests) == 1, RECOVERY_FRAMES + 2, "the first request")
    first = next(transmission for transmission, packet in bus.packets() if packet.pid == Pid.SETUP)
    assert first.start - reset.end >= RECOVERY_FRAMES * FRAME
    keep_alives = [start for start in device.keep_alives if reset.end < start < first.start]
    assert len(keep_alives) >= RECOVERY_FRAMES
    for a, b in pairwise(keep_alives):
        assert abs(b - a - FRAME) <= 1, (a, b)
    check_clean(bus, device)


@cocotb.test()
async def test_enumeration(dut: "DUT"):
    """The documented requests, in order, leave the gamepad addressed and
    configured"""
    device = Gamepad()
    bus, _ = await setup(dut, device)
    await connect(dut, device)
    assert device.requests == EXPECTED_REQUESTS
    assert (device.address, device.configuration, device.idle_rate) == (1, 1, 0)
    check_clean(bus, device)


@cocotb.test()
async def test_polling(dut: "DUT"):
    """A keep-alive every frame, and an `IN` to endpoint 1 every
    `poll_frames` frames, which the gamepad `NAK`s while it has nothing"""
    device = Gamepad()
    bus, reports = await setup(dut, device)
    await connect(dut, device)
    start = bus.clock
    await run_frames(dut, 4 * POLL_FRAMES + 1)
    keep_alives = [clock for clock in device.keep_alives if clock > start]
    assert len(keep_alives) >= 4 * POLL_FRAMES
    for a, b in pairwise(keep_alives):
        assert abs(b - a - FRAME) <= 1, (a, b)
    polls = [transmission.start for transmission, packet in bus.packets()
             if transmission.start > start and packet.pid == Pid.IN]
    assert len(polls) >= 4
    for a, b in pairwise(polls):
        assert abs(b - a - POLL_FRAMES * FRAME) <= clocks_per_bit() + 1, (a, b)
    assert all(packet.endpoint == 1 and packet.address == 1 for transmission, packet in bus.packets()
               if transmission.start > start and packet.pid == Pid.IN)
    assert reports.reports == []
    assert int(dut.connected.value) == 1
    check_clean(bus, device)


@cocotb.test()
async def test_reports(dut: "DUT"):
    """Each report comes out once, in order"""
    device = Gamepad()
    bus, reports = await setup(dut, device)
    await connect(dut, device)
    sent = [NEUTRAL_REPORT, bytes.fromhex("017f7f007f2f0000"), bytes.fromhex("017f7fff7f0f1000"), b"\x55\xaa"]
    device.reports.extend(sent)
    await wait_for(dut, lambda: len(device.delivered) == len(sent), (len(sent) + 2) * POLL_FRAMES, "the reports")
    await run_frames(dut, 1)
    assert device.delivered == sent
    assert reports.reports == sent
    assert int(dut.report_data.value).to_bytes(8, "little")[:2] == sent[-1]
    check_clean(bus, device)


@cocotb.test()
async def test_missed_ack(dut: "DUT"):
    """A report sent again (same toggle) because the gamepad missed the
    host's `ACK` comes out once"""
    device = Gamepad()
    bus, reports = await setup(dut, device)
    await connect(dut, device)
    device.miss_acks = 1
    sent = [bytes.fromhex("017f7f7f002f0000"), bytes.fromhex("017f7f7fff0f2000")]
    device.reports.extend(sent)
    await wait_for(dut, lambda: len(device.delivered) == len(sent), (len(sent) + 3) * POLL_FRAMES, "the reports")
    await run_frames(dut, 1)
    assert reports.reports == sent
    check_clean(bus, device)


@cocotb.test()
async def test_broken_report(dut: "DUT"):
    """A report with a broken CRC gets no `ACK` and doesn't come out"""
    device = Gamepad()
    bus, reports = await setup(dut, device)
    await connect(dut, device)
    device.corrupt_reports = 1
    device.reports.append(bytes.fromhex("017f7f7f7f4f0000"))
    await wait_for(dut, lambda: len(device.delivered) == 1, 4 * POLL_FRAMES, "the report")
    await run_frames(dut, 1)
    assert reports.reports == device.delivered
    check_clean(bus, device)


@cocotb.test()
async def test_stalled_set_idle(dut: "DUT"):
    """A gamepad that stalls `SET_IDLE` still gets enumerated"""
    device = Gamepad()
    device.stall_set_idle = True
    bus, reports = await setup(dut, device)
    await connect(dut, device)
    assert device.requests == EXPECTED_REQUESTS
    assert device.idle_rate is None
    device.reports.append(NEUTRAL_REPORT)
    await wait_for(dut, lambda: reports.reports == [NEUTRAL_REPORT], 3 * POLL_FRAMES, "the report")
    check_clean(bus, device)


async def check_device_clock(dut: "DUT", skew: float):
    device = Gamepad(skew)
    bus, reports = await setup(dut, device)
    await connect(dut, device)
    device.reports.append(NEUTRAL_REPORT)
    await wait_for(dut, lambda: reports.reports == [NEUTRAL_REPORT], 3 * POLL_FRAMES, "the report")
    check_clean(bus, device)


@cocotb.test()
async def test_slow_device(dut: "DUT"):
    """A gamepad whose clock is 1.5% slow"""
    await check_device_clock(dut, 1.015)


@cocotb.test()
async def test_fast_device(dut: "DUT"):
    """A gamepad whose clock is 1.5% fast"""
    await check_device_clock(dut, 0.985)


@cocotb.test()
async def test_response_timeout(dut: "DUT"):
    """An answer that starts 15 bit times after the end of the host's packet
    (its EOP's SE0) is taken, and one that starts 18 bit times after has
    timed out: it gets no `ACK`, and enough of them drop the gamepad"""
    device = Gamepad()
    bus, reports = await setup(dut, device)
    await connect(dut, device)
    # The delay counts from when the host lets go, a bit time after the SE0
    device.response_delay = 14
    device.reports.append(NEUTRAL_REPORT)
    await wait_for(dut, lambda: reports.reports == [NEUTRAL_REPORT], 3 * POLL_FRAMES, "the report")
    device.response_delay = 17
    device.reports.append(bytes.fromhex("017f7f007f0f0000"))
    await wait_for(dut, lambda: int(dut.connected.value) == 0, (MAX_ERRORS + 1) * POLL_FRAMES + 1, "the drop")
    assert device.delivered == [NEUTRAL_REPORT]
    assert reports.reports == [NEUTRAL_REPORT]
    check_clean(bus, device)


@cocotb.test()
async def test_silent_device(dut: "DUT"):
    """A gamepad that stops answering is dropped after `max_errors` polls, and
    reset and enumerated again once it answers"""
    device = Gamepad()
    bus, reports = await setup(dut, device)
    await connect(dut, device)
    device.silent = True
    await wait_for(dut, lambda: int(dut.connected.value) == 0, (MAX_ERRORS + 1) * POLL_FRAMES + 1, "the drop")
    device.silent = False
    await wait_for(dut, lambda: len(device.resets) == 2, ATTACH_FRAMES + RESET_FRAMES + 2, "another reset")
    await wait_for(dut, lambda: int(dut.connected.value) == 1, CONNECT_FRAMES, "the host to connect again")
    assert device.requests == EXPECTED_REQUESTS * 2
    device.reports.append(NEUTRAL_REPORT)
    await wait_for(dut, lambda: reports.reports == [NEUTRAL_REPORT], 3 * POLL_FRAMES, "the report")
    check_clean(bus, device)


@cocotb.test()
async def test_unplugged(dut: "DUT"):
    """An unplugged gamepad is dropped at once, the host leaves the line
    alone, and plugging it back in starts again"""
    device = Gamepad()
    bus, reports = await setup(dut, device)
    await connect(dut, device)
    await run_frames(dut, 0.5)
    device.attached = False
    await wait_for(dut, lambda: int(dut.connected.value) == 0, 1, "the drop")
    await run_frames(dut, 1)
    count = len(bus.transmissions)
    await run_frames(dut, 2 * ATTACH_FRAMES)
    assert len(bus.transmissions) == count
    await connect(dut, device)
    assert len(device.resets) == 2
    device.reports.append(NEUTRAL_REPORT)
    await wait_for(dut, lambda: reports.reports == [NEUTRAL_REPORT], 3 * POLL_FRAMES, "the report")
    check_clean(bus, device)
