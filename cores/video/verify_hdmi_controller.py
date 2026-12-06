"""Tests for the HDMI controller (`hdmi_controller`), end to end, against
the HDMI 1.4 specification (modelled in `hdmi.py` and `tmds.py`).

The `test` script builds it with a small frame (16x4 visible in 112x10,
with just enough horizontal blanking for its Data Islands, and HSYNC and
VSYNC changing in the middle of them), and audio at 62.5 pixel clocks a
sample, so a dozen frames carry a couple of hundred samples. Each pixel
clock cycle, the test drives a random colour, as a frame buffer would, and
records the timing generator's sync levels and data enable. The audio
levels change at random on their own clock, and the test records the
samples the `audio_sampler` makes of them.

It deserializes `lane_bits` and checks the whole stream as a sink would see
it, without knowing where the controller puts things:

- Every character is a video character on visible pixels, and elsewhere a
  control character, a guard band or TERC4 on all three channels.
- The periods follow each other as section 5.2 says: a Video Leading Guard
  Band of two characters before every Video Data Period, Data Islands of
  whole packets between two guard bands, Control Periods of at least 12
  characters between them that end with the right Preamble, and no other
  CTL values; an Extended Control Period (32 characters) every frame.
- Channel 0 carries HSYNC and VSYNC everywhere but in video, and its bit 3 is
  0 only on an island's first packet character.
- Every packet's header and subpackets are BCH codewords, and every packet
  is valid: null, Audio Clock Regeneration with N and CTS, the AVI and Audio
  InfoFrames, or Audio Sample packets.
- The packets follow the delivery rules: the audio samples go out in order,
  as IEC 60958 frames, each within a line and a sample period of being made,
  and whenever one is waiting, an Audio Sample packet goes out; one Audio
  Clock Regeneration packet every N / 128 samples; both InfoFrames in every
  two frames.
- Visible pixels are their colours, TMDS-encoded (see
  `verify_dvi_controller.py`).
"""

import math
import os
import random
from dataclasses import dataclass
from itertools import groupby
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
    EXTENDED_CONTROL_PERIOD,
    ISLAND_GUARD_BAND,
    ISLAND_PREAMBLE,
    MAX_ISLAND_PACKETS,
    MIN_CONTROL_PERIOD,
    NULL,
    PACKET_LENGTH,
    PREAMBLE_LENGTH,
    TERC4_WORDS,
    VIDEO_GUARD_BAND,
    VIDEO_PREAMBLE,
    Packet,
    avi_infoframe,
    channel_status,
    check_audio_samples,
    check_clock_regeneration,
    check_infoframe,
    check_null,
    read_packet,
)
from cores.video.timing import Timing
from cores.video.tmds import CLOCK_CHARACTER, CONTROL_TOKENS, deserialize, encode

if TYPE_CHECKING:
    from hdmi_controller import HdmiController as DUT

SHIFT_PERIOD = 2
PIXEL_PERIOD = 5 * SHIFT_PERIOD
AUDIO_PERIOD = 7
FRAMES = 12

PIXEL_CLOCK_FREQUENCY = int(os.environ.get("GENERIC_pixel_clock_frequency", "25000000"))
SAMPLE_RATE = int(os.environ.get("GENERIC_audio_sample_rate", "48000"))
N = int(os.environ.get("GENERIC_audio_clock_n", "6144"))
CTS = PIXEL_CLOCK_FREQUENCY * N // (128 * SAMPLE_RATE)
SAMPLE_PERIOD = math.ceil(PIXEL_CLOCK_FREQUENCY / SAMPLE_RATE)

#: Each control token's control bits, (C1 << 1) | C0
CONTROL_WORDS = {token: control for control, token in CONTROL_TOKENS.items()}

Characters = tuple[int, int, int]


@dataclass(frozen=True)
class Pixel:
    """What the controller samples at the end of a pixel clock cycle"""

    x: int
    y: int
    colour: int
    data_enable: int
    hsync: int
    vsync: int


@dataclass(frozen=True)
class Run:
    """A run of characters of one kind: `video`, `control`, `video guard` or
    `island` (guard bands and packets)"""

    kind: str
    start: int
    length: int

    @property
    def end(self) -> int:
        return self.start + self.length


def classify(characters: Characters) -> str:
    """What a character sent outside the visible pixels is, from all three
    channels"""
    c0, c1, c2 = characters
    if all(character in CONTROL_WORDS for character in characters):
        return "control"
    if characters == VIDEO_GUARD_BAND:
        return "video guard"
    if c1 == c2 == ISLAND_GUARD_BAND and TERC4_WORDS.get(c0, 0) >> 2 == 0b11:
        return "island guard"
    if all(character in TERC4_WORDS for character in characters):
        return "island data"
    return "invalid"


def sync_levels(kind: str, c0: int) -> tuple[int, int]:
    """HSYNC and VSYNC, from channel 0: control bits C0 and C1, or TERC4 bits
    D0 and D1"""
    word = CONTROL_WORDS[c0] if kind == "control" else TERC4_WORDS[c0]
    return word & 1, word >> 1 & 1


async def run_frames(dut: "DUT", timing: Timing) -> tuple[list[Pixel], list[Characters], list[tuple[int, int, int]]]:
    """Run the controller for `FRAMES` frames. Return each pixel, the
    characters sent for it, and the samples the sampler made: the pixel
    clock cycle each was valid in, and its left and right values."""
    rng = random.Random(0)
    dut.video_data.value = 0
    dut.audio_left.value = 0
    dut.audio_right.value = 0
    cocotb.start_soon(Clock(dut.shift_clock, SHIFT_PERIOD, unit="ns").start(start_high=False))
    cocotb.start_soon(Clock(dut.pixel_clock, PIXEL_PERIOD, unit="ns").start(start_high=False))
    cocotb.start_soon(Clock(dut.audio_clock, AUDIO_PERIOD, unit="ns").start(start_high=False))

    async def drive_audio():
        while True:
            for _ in range(rng.randrange(1, 100)):
                await FallingEdge(dut.audio_clock)
            dut.audio_left.value = rng.randrange(1 << 16)
            dut.audio_right.value = rng.randrange(1 << 16)

    def to_signed(value: int) -> int:
        return value - (1 << 16) if value & 0x8000 else value

    # Edge 0 samples (0, 0) in the colour the test starts with, and the
    # pixels recorded start with the cycle that edge 1 ends
    inactive = 1 - timing.sync_active
    pixels = [Pixel(x=0, y=0, colour=0, data_enable=1, hsync=inactive, vsync=inactive)]
    made: list[tuple[int, int, int]] = []

    async def drive_pixels():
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
            if dut.sampler.sample_valid.value == 1:
                made.append((len(pixels) - 1, to_signed(int(dut.sampler.sample_left.value)),
                             to_signed(int(dut.sampler.sample_right.value))))

    cocotb.start_soon(drive_audio())
    cocotb.start_soon(drive_pixels())
    frame = timing.h_total * timing.v_total
    samples = []
    for _ in range(5 * (FRAMES * frame + 2)):
        await RisingEdge(dut.shift_clock)
        await FallingEdge(dut.shift_clock)
        samples.append(int(dut.lane_bits.value))

    # As for the DVI controller, pixel clock edge k's characters go out from
    # shift clock edge 2 + 5k + 3
    start, lanes = deserialize(samples)
    assert start == 5
    pixels = pixels[:FRAMES * frame]
    assert all(len(lane) >= len(pixels) for lane in lanes)
    for index, clock in enumerate(lanes[3][:len(pixels)]):
        assert clock == CLOCK_CHARACTER, f"Clock lane sent {clock:#012b} in character {index}"
    stream = list(zip(lanes[0], lanes[1], lanes[2]))[:len(pixels)]
    return pixels, stream, made


def check_video(pixels: list[Pixel], stream: list[Characters]):
    """Visible pixels are their colours, TMDS-encoded, with the disparity
    starting from 0 after each non-video character"""
    for channel in range(3):
        count = 0
        for pixel, characters in zip(pixels, stream):
            if not pixel.data_enable:
                count = 0
                continue
            wanted, count = encode(pixel.colour >> 8 * channel & 0xFF, count)
            assert characters[channel] == wanted, f"Channel {channel} at {pixel}"


def check_runs(runs: list[Run], kinds: list[str], stream: list[Characters], frame: int):
    """The periods follow each other as section 5.2 says. The first and last
    runs may be cut short, so they're only checked as neighbours."""
    for index in range(1, len(runs) - 1):
        before, run, after = runs[index - 1], runs[index], runs[index + 1]
        where = f"{run.kind} at character {run.start}"
        if run.kind == "video":
            assert before.kind == "video guard", f"{where} follows {before.kind}"
            assert after.kind == "control", f"{where} is followed by {after.kind}"
        elif run.kind == "video guard":
            assert run.length == 2, f"{where} is {run.length} characters"
            assert (before.kind, after.kind) == ("control", "video"), f"{where} is between {before.kind} and {after.kind}"
        elif run.kind == "island":
            parts = kinds[run.start:run.end]
            packets, extra = divmod(run.length - 4, PACKET_LENGTH)
            assert parts[:2] == parts[-2:] == ["island guard"] * 2, f"{where} doesn't start and end with guard bands"
            assert parts[2:-2] == ["island data"] * (run.length - 4), f"{where} has guard bands inside"
            assert extra == 0 and 1 <= packets <= MAX_ISLAND_PACKETS, f"{where} is {run.length} characters"
            assert before.kind == after.kind == "control", f"{where} is between {before.kind} and {after.kind}"
            for offset in range(run.length - 4):
                bit_3 = TERC4_WORDS[stream[run.start + 2 + offset][0]] >> 3
                assert bit_3 == (offset != 0), f"Channel 0 bit 3 is {bit_3} at character {offset} of {where}"
        elif run.kind == "control":
            assert run.length >= MIN_CONTROL_PERIOD, f"{where} is {run.length} characters"
            ctl = [(CONTROL_WORDS[c1], CONTROL_WORDS[c2]) for _, c1, c2 in stream[run.start:run.end]]
            preamble = {"video guard": VIDEO_PREAMBLE, "island": ISLAND_PREAMBLE}.get(after.kind)
            assert preamble is not None, f"{where} is followed by {after.kind}"
            assert ctl[-PREAMBLE_LENGTH:] == [preamble] * PREAMBLE_LENGTH, f"{where} ends with {ctl[-PREAMBLE_LENGTH:]}"
            assert ctl[:-PREAMBLE_LENGTH] == [(0, 0)] * (run.length - PREAMBLE_LENGTH), f"{where} has CTL set before its preamble"
    for start in range(0, len(kinds) - frame + 1, frame):
        assert any(run.kind == "control" and run.length >= EXTENDED_CONTROL_PERIOD and start <= run.start < start + frame
                   for run in runs), f"No Extended Control Period in the frame from character {start}"


def read_packets(runs: list[Run], stream: list[Characters]) -> list[tuple[int, Packet]]:
    """Every whole island's packets, with the character each starts at"""
    packets = []
    for run in runs[:-1]:
        if run.kind != "island":
            continue
        for start in range(run.start + 2, run.end - 2, PACKET_LENGTH):
            words = [(TERC4_WORDS[c0], TERC4_WORDS[c1], TERC4_WORDS[c2])
                     for c0, c1, c2 in stream[start:start + PACKET_LENGTH]]
            packets.append((start, read_packet(words)))
    return packets


@cocotb.test()
async def verify_hdmi(dut: "DUT"):
    timing = Timing.from_environment()
    frame = timing.h_total * timing.v_total
    pixels, stream, made = await run_frames(dut, timing)

    kinds = ["video" if pixel.data_enable else classify(characters) for pixel, characters in zip(pixels, stream)]
    if "invalid" in kinds:
        index = kinds.index("invalid")
        raise AssertionError(f"Invalid characters {[f'{c:#012b}' for c in stream[index]]} at {pixels[index]}")
    check_video(pixels, stream)

    for pixel, kind, characters in zip(pixels, kinds, stream):
        if kind not in ("video", "video guard"):
            assert sync_levels(kind, characters[0]) == (pixel.hsync, pixel.vsync), f"Sync in {kind} at {pixel}"

    merged = ["island" if kind.startswith("island") else kind for kind in kinds]
    runs = []
    position = 0
    for kind, group in groupby(merged):
        length = len(list(group))
        runs.append(Run(kind, position, length))
        position += length
    check_runs(runs, kinds, stream, frame)

    packets = read_packets(runs, stream)
    status = channel_status(SAMPLE_RATE)
    iec_frame = 0
    sent: list[tuple[int, tuple[int, int]]] = []
    regenerations = 0
    infoframes: dict[int, list[int]] = {AVI_INFOFRAME: [], AUDIO_INFOFRAME: []}
    for start, packet in packets:
        # The samples made by now that can be in this packet: the slot's
        # packet is chosen on the edge before its first character, and a
        # sample is stored on the edge that ends the cycle it's valid in
        waiting = [sample for sample in made if sample[0] <= start - 2][len(sent):]
        if packet.type == AUDIO_SAMPLE:
            samples, iec_frame = check_audio_samples(packet, status, iec_frame)
            assert len(samples) >= min(4, len(waiting)), f"Packet at {start} carries {len(samples)} of {len(waiting)} waiting"
            sent += [(start, sample) for sample in samples]
        else:
            assert not waiting, f"{len(waiting)} samples waiting for the packet at {start}, which is {packet.type:#04x}"
            if packet.type == NULL:
                check_null(packet)
            elif packet.type == AUDIO_CLOCK_REGENERATION:
                check_clock_regeneration(packet, N, CTS)
                regenerations += 1
            elif packet.type == AVI_INFOFRAME:
                check_infoframe(packet, AVI_INFOFRAME, 2, avi_infoframe(1, False))
                infoframes[AVI_INFOFRAME].append(start // frame)
            elif packet.type == AUDIO_INFOFRAME:
                check_infoframe(packet, AUDIO_INFOFRAME, 1, AUDIO_INFOFRAME_DATA)
                infoframes[AUDIO_INFOFRAME].append(start // frame)
            else:
                raise AssertionError(f"Packet type {packet.type:#04x} at {start}")

    counts = {kind: sum(packet.type == kind for _, packet in packets)
              for kind in (NULL, AUDIO_CLOCK_REGENERATION, AUDIO_SAMPLE, AVI_INFOFRAME, AUDIO_INFOFRAME)}
    dut._log.info(f"{sum(run.kind == 'island' for run in runs)} islands, packets by type {counts}, "
                  f"{len(sent)} of {len(made)} samples sent")

    # The samples, in order, each within a line and a sample period of
    # being made (section 7.8.1's jitter limit), and only the last few left
    assert [sample for _, sample in sent] == [(left, right) for _, left, right in made[:len(sent)]]
    for (start, _), (valid, _, _) in zip(sent, made):
        assert start - valid <= timing.h_total + SAMPLE_PERIOD, f"Sample made at {valid} sent at {start}"
    assert len(made) - len(sent) <= 8
    assert len(sent) > 192, "Not enough samples for a whole channel status block"

    # One regeneration packet per N / 128 samples made, the last one perhaps
    # not sent yet
    assert len(made) * 128 // N - 1 <= regenerations <= len(made) * 128 // N
    # Both InfoFrames in every two frames
    for kind, frames in infoframes.items():
        for first in range(FRAMES - 1):
            assert first in frames or first + 1 in frames, f"No InfoFrame {kind:#04x} in frames {first} and {first + 1}"
