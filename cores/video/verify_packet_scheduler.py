"""Tests for the packet scheduler (`packet_scheduler`), against the HDMI 1.4
specification's packets (sections 5.3, 7 and 8.2, modelled in `hdmi.py`).

The test drives the pixel clock, samples, frame starts and packet slots (a
`packet_load` cycle), and reads each slot's packet after the edge that ends
its load cycle. The `test` script builds it with the defaults (48 kHz, N =
6144, 640x480) and with 32 kHz, N = 4576 (not a multiple of 128), and a
16:9 VIC.

The scheduler has no reset, so its state carries from one test to the next:
`Scheduler` counts the samples it has been given and has sent since the
simulation started, and each test ends by sending everything still waiting.
"""

import os
import random
from collections import deque
from typing import TYPE_CHECKING

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

from cores.video.hdmi import (
    AUDIO_CLOCK_REGENERATION,
    AUDIO_INFOFRAME,
    AUDIO_INFOFRAME_DATA,
    AUDIO_SAMPLE,
    AVI_INFOFRAME,
    BLOCK_FRAMES,
    NULL,
    Packet,
    avi_infoframe,
    channel_status,
    check_audio_samples,
    check_clock_regeneration,
    check_infoframe,
    check_null,
)

if TYPE_CHECKING:
    from packet_scheduler import PacketScheduler as DUT


def generic(name: str, default: int) -> int:
    value = os.environ.get(f"GENERIC_{name}")
    if value is None:
        return default
    return int(value.lower() == "true") if value.lower() in ("true", "false") else int(value)


SAMPLE_RATE = generic("audio_sample_rate", 48_000)
N = generic("audio_clock_n", 6144)
CTS = generic("audio_clock_cts", 25_000)
VIC = generic("video_id_code", 1)
WIDE = bool(generic("wide_aspect", 0))
STATUS = channel_status(SAMPLE_RATE)


def read_packet(dut: "DUT") -> Packet:
    body = int(dut.subpackets.value).to_bytes(28, "little")
    return Packet(int(dut.header.value).to_bytes(3, "little"),
                  (body[0:7], body[7:14], body[14:21], body[21:28]))


class Scheduler:
    """Drives the scheduler a pixel clock cycle at a time, and keeps track of
    the samples it has been given (which time the regeneration packets) and
    sent (which number the IEC 60958 frames), in every test so far"""

    arrived = 0
    sent = 0

    def __init__(self, dut: "DUT"):
        self.dut = dut
        dut.sample_valid.value = 0
        dut.sample_left.value = 0
        dut.sample_right.value = 0
        dut.frame_start.value = 0
        dut.packet_load.value = 0
        cocotb.start_soon(Clock(dut.pixel_clock, 10, unit="ns").start(start_high=False))

    async def cycle(self, sample: tuple[int, int] | None = None, frame_start: bool = False,
                    load: bool = False) -> Packet | None:
        dut = self.dut
        await FallingEdge(dut.pixel_clock)
        dut.sample_valid.value = sample is not None
        if sample is not None:
            Scheduler.arrived += 1
            dut.sample_left.value = sample[0] & 0xFFFF
            dut.sample_right.value = sample[1] & 0xFFFF
        dut.frame_start.value = frame_start
        dut.packet_load.value = load
        await RisingEdge(dut.pixel_clock)
        await FallingEdge(dut.pixel_clock)
        dut.sample_valid.value = 0
        dut.frame_start.value = 0
        dut.packet_load.value = 0
        return read_packet(dut) if load else None

    async def load(self) -> Packet:
        packet = await self.cycle(load=True)
        assert packet is not None
        return packet

    def samples(self, packet: Packet) -> list[tuple[int, int]]:
        """The samples in an Audio Sample packet, checked against the spec"""
        samples, _ = check_audio_samples(packet, STATUS, Scheduler.sent % BLOCK_FRAMES)
        Scheduler.sent += len(samples)
        return samples

    @staticmethod
    def regenerations(arrived: int) -> int:
        """How many regeneration packets are due once `arrived` samples have
        arrived: one every N / 128 samples"""
        return arrived * 128 // N

    async def finish(self):
        """Send everything waiting, until a slot is null"""
        while (packet := await self.load()).type != NULL:
            if packet.type == AUDIO_SAMPLE:
                self.samples(packet)
        check_null(packet)
        assert Scheduler.sent == Scheduler.arrived


def check_avi(packet: Packet):
    check_infoframe(packet, AVI_INFOFRAME, 2, avi_infoframe(VIC, WIDE))


def check_audio_infoframe(packet: Packet):
    check_infoframe(packet, AUDIO_INFOFRAME, 1, AUDIO_INFOFRAME_DATA)


@cocotb.test()
async def verify_infoframes(dut: "DUT"):
    """Each frame start makes the AVI and Audio InfoFrames due, once each,
    then the slots are null."""
    scheduler = Scheduler(dut)
    check_null(await scheduler.load())
    for _ in range(2):
        await scheduler.cycle(frame_start=True)
        check_avi(await scheduler.load())
        check_audio_infoframe(await scheduler.load())
        check_null(await scheduler.load())
        check_null(await scheduler.load())
    await scheduler.finish()


@cocotb.test()
async def verify_clock_regeneration(dut: "DUT"):
    """A regeneration packet, with N and CTS, is due every N / 128 samples
    (128 fs / N a second), so after `k` samples there have been `k` 128 / N
    of them, rounded down."""
    scheduler = Scheduler(dut)
    regenerations = 0
    before = Scheduler.arrived
    for count in range(1, 3 * N // 128 + 2):
        await scheduler.cycle(sample=(count, -count))
        assert scheduler.samples(await scheduler.load()) == [(count, -count)]
        packet = await scheduler.load()
        if packet.type == AUDIO_CLOCK_REGENERATION:
            check_clock_regeneration(packet, N, CTS)
            regenerations += 1
        else:
            check_null(packet)
        expected = scheduler.regenerations(Scheduler.arrived) - scheduler.regenerations(before)
        assert regenerations == expected, f"{regenerations} regeneration packets after {count} samples"
    await scheduler.finish()


@cocotb.test()
async def verify_audio_samples(dut: "DUT"):
    """Samples arrive and slots come at random. Each slot carries every
    sample waiting, up to four, in order, as IEC 60958 frames, over several
    channel status blocks. A sample arriving on a slot's load cycle waits
    for the next one."""
    scheduler = Scheduler(dut)
    rng = random.Random(0)
    waiting: deque[tuple[int, int]] = deque()
    sent = 0
    while sent < 3 * BLOCK_FRAMES:
        sample = None
        if len(waiting) < 8 and rng.random() < 0.3:
            sample = (rng.randrange(-32768, 32768), rng.randrange(-32768, 32768))
        load = rng.random() < 0.15
        packet = await scheduler.cycle(sample=sample, load=load)
        if packet is not None:
            if waiting:
                count = min(4, len(waiting))
                expected = [waiting.popleft() for _ in range(count)]
                assert packet.type == AUDIO_SAMPLE, f"Slot with {count} samples waiting sent {packet.type:#04x}"
                assert scheduler.samples(packet) == expected
                sent += count
            else:
                assert packet.type != AUDIO_SAMPLE, "Audio Sample packet with no samples waiting"
        if sample is not None:
            waiting.append(sample)
    while waiting:
        count = min(4, len(waiting))
        assert scheduler.samples(await scheduler.load()) == [waiting.popleft() for _ in range(count)]
    await scheduler.finish()


@cocotb.test()
async def verify_priority(dut: "DUT"):
    """With samples waiting and everything due at once, the slots send the
    samples, then Audio Clock Regeneration, the AVI InfoFrame and the Audio
    InfoFrame, then null packets."""
    scheduler = Scheduler(dut)
    # Give it samples until the next one makes a regeneration packet due
    count = 0
    while scheduler.regenerations(Scheduler.arrived + 1) == scheduler.regenerations(Scheduler.arrived):
        await scheduler.cycle(sample=(count, count))
        count += 1
        if count % 4 == 0:
            scheduler.samples(await scheduler.load())
    await scheduler.finish()
    await scheduler.cycle(frame_start=True)
    for count in range(6):
        await scheduler.cycle(sample=(1000 + count, -1000 - count))
    assert scheduler.samples(await scheduler.load()) == [(1000 + count, -1000 - count) for count in range(4)]
    assert scheduler.samples(await scheduler.load()) == [(1004, -1004), (1005, -1005)]
    check_clock_regeneration(await scheduler.load(), N, CTS)
    check_avi(await scheduler.load())
    check_audio_infoframe(await scheduler.load())
    await scheduler.finish()
