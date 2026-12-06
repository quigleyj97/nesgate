"""HDMI's additions to DVI, from the HDMI 1.4 specification, as a reference
for the testbenches: the TERC4 code and guard bands, the preambles, the data
island packets and their BCH error correction, the packets the HDMI
controller sends (CEA-861's InfoFrames, Audio Clock Regeneration and Audio
Sample packets), and IEC 60958's channel status.

Characters are integers with bit 0 the first bit on the wire, as in
`tmds.py`. The spec's tables write them `q_out[9:0]`, bit 9 first, as here.
"""

from dataclasses import dataclass

#: TERC4 (TMDS Error Reduction Coding), section 5.4.3: the character for each
#: 4-bit word D3-D0
TERC4 = [
    0b1010011100, 0b1001100011, 0b1011100100, 0b1011100010,
    0b0101110001, 0b0100011110, 0b0110001110, 0b0100111100,
    0b1011001100, 0b0100111001, 0b0110011100, 0b1011000110,
    0b1010001110, 0b1001110001, 0b0101100011, 0b1011000011,
]

#: The word each TERC4 character decodes to
TERC4_WORDS = {character: word for word, character in enumerate(TERC4)}

#: The Video Leading Guard Band (section 5.2.2.1), by channel
VIDEO_GUARD_BAND = (0b1011001100, 0b0100110011, 0b1011001100)

#: Channels 1 and 2 of a Data Island Guard Band (section 5.2.3.3). Channel 0
#: sends TERC4 of 0b11, VSYNC, HSYNC (`island_guard_band_channel_0`).
ISLAND_GUARD_BAND = 0b0100110011

#: Each Preamble's control signals (Table 5-2), as `(CTL1 << 1 | CTL0,
#: CTL3 << 1 | CTL2)`: the control bits (C1, C0) of channels 1 and 2
VIDEO_PREAMBLE = (0b01, 0b00)
ISLAND_PREAMBLE = (0b01, 0b01)
#: A Preamble is eight characters
PREAMBLE_LENGTH = 8
#: Every Control Period is at least this many characters (tS,min)
MIN_CONTROL_PERIOD = 12
#: ... and one this long comes at least every 50 ms (tEXTS,min)
EXTENDED_CONTROL_PERIOD = 32

#: A packet is 32 characters
PACKET_LENGTH = 32
#: A Data Island has at most this many packets
MAX_ISLAND_PACKETS = 18

#: The BCH codes' generator polynomial, G(x) = 1 + x^6 + x^7 + x^8 (section
#: 5.2.3.5)
BCH_GENERATOR = 1 << 8 | 1 << 7 | 1 << 6 | 1


def island_guard_band_channel_0(vsync: int, hsync: int) -> int:
    """Channel 0's character in a Data Island Guard Band"""
    return TERC4[0b1100 | vsync << 1 | hsync]


def bch_remainder(bits: list[int]) -> int:
    """The remainder of dividing a block by G(x), reading the first bit sent
    as the highest power of x. A block is a codeword if it's 0."""
    remainder = 0
    for bit in bits:
        remainder = remainder << 1 | bit
        if remainder >> 8:
            remainder ^= BCH_GENERATOR
    return remainder


def bch_parity(data: list[int]) -> list[int]:
    """The 8 parity bits that follow `data` (24 bits for the header's
    BCH(32,24), 56 for a subpacket's BCH(64,56)): the remainder of
    data(x) x^8, highest power first, which makes the block a multiple of
    G(x)."""
    remainder = bch_remainder(data + [0] * 8)
    return [remainder >> (7 - index) & 1 for index in range(8)]


def bits_of(data: bytes) -> list[int]:
    """Bytes as they're sent: byte 0 first, each bit 0 first"""
    return [byte >> index & 1 for byte in data for index in range(8)]


def bytes_of(bits: list[int]) -> bytes:
    return bytes(sum(bit << index for index, bit in enumerate(bits[start:start + 8]))
                 for start in range(0, len(bits), 8))


@dataclass(frozen=True)
class Packet:
    """A packet's three header bytes (HB0-HB2) and four subpackets of seven
    bytes (SB0-SB6), without their parity"""

    header: bytes
    subpackets: tuple[bytes, bytes, bytes, bytes]

    @property
    def type(self) -> int:
        return self.header[0]

    @property
    def body(self) -> bytes:
        """The packet bytes PB0-PB27: the subpackets in order"""
        return b"".join(self.subpackets)


def packet_characters(packet: Packet) -> list[tuple[int, int, int]]:
    """What a packet puts on each channel in each of its 32 characters
    (Figure 5-4): the header's BCH block on channel 0 bit 2, and subpacket
    `k`'s BCH block on bit `k` of channels 1 (its even bits) and 2 (its odd
    bits). Channel 0's other bits (HSYNC, VSYNC and bit 3) are left 0."""
    header = bits_of(packet.header)
    header += bch_parity(header)
    blocks = []
    for subpacket in packet.subpackets:
        bits = bits_of(subpacket)
        blocks.append(bits + bch_parity(bits))
    characters = []
    for index in range(PACKET_LENGTH):
        channel_1 = sum(block[2 * index] << k for k, block in enumerate(blocks))
        channel_2 = sum(block[2 * index + 1] << k for k, block in enumerate(blocks))
        characters.append((header[index] << 2, channel_1, channel_2))
    return characters


class BchError(Exception):
    pass


def read_packet(words: list[tuple[int, int, int]]) -> Packet:
    """Put a packet back together from the TERC4 words of its 32 characters
    on channels 0-2, checking each BCH block"""
    assert len(words) == PACKET_LENGTH
    header = [channel_0 >> 2 & 1 for channel_0, _, _ in words]
    if bch_remainder(header):
        raise BchError(f"Header {bytes_of(header[:24]).hex()} fails its BCH check")
    subpackets = []
    for k in range(4):
        block = []
        for _, channel_1, channel_2 in words:
            block += [channel_1 >> k & 1, channel_2 >> k & 1]
        if bch_remainder(block):
            raise BchError(f"Subpacket {k} {bytes_of(block[:56]).hex()} fails its BCH check")
        subpackets.append(bytes_of(block[:56]))
    return Packet(bytes_of(header[:24]), tuple(subpackets))  # type: ignore[arg-type]


# region Packet types (Table 5-8)
NULL = 0x00
AUDIO_CLOCK_REGENERATION = 0x01
AUDIO_SAMPLE = 0x02
AVI_INFOFRAME = 0x82
AUDIO_INFOFRAME = 0x84
# endregion


def infoframe_checksum_ok(packet: Packet) -> bool:
    """An InfoFrame's header, its `length` data bytes and its checksum (PB0)
    add up to 0 (Table 5-15)"""
    length = packet.header[2] & 0x1F
    return (sum(packet.header) + sum(packet.body[:length + 1])) % 256 == 0


def avi_infoframe(video_id_code: int, wide: bool) -> bytes:
    """The AVI InfoFrame's data bytes 1-13 (Table 8-2), for RGB with no
    active format, bars, scan, colorimetry or repetition information, and the
    default quantization range: Y = 0, M = 4:3 (1) or 16:9 (2), R = the
    picture's aspect (8), and the VIC"""
    aspect = 0b10 if wide else 0b01
    return bytes([0x00, aspect << 4 | 0b1000, 0x00, video_id_code, 0x00] + [0] * 8)


#: The Audio InfoFrame's data bytes 1-10 (Table 8-8) for 2-channel L-PCM:
#: CC = 1 (two channels), and the coding type, sample size and frequency
#: from the stream header (0), as HDMI requires. CA = 0: front left and right.
AUDIO_INFOFRAME_DATA = bytes([0x01] + [0] * 9)


def channel_status(sample_rate: int) -> list[int]:
    """The 192 IEC 60958-3 consumer channel status bits of a 16-bit,
    2-channel L-PCM stream, bit 0 first: consumer use, linear PCM, no
    copyright asserted, no emphasis, mode 0, general category, source and
    channel numbers not given, the sampling frequency, clock accuracy level
    II, and a 16-bit word (of at most 20)."""
    frequency_codes = {44_100: 0b0000, 48_000: 0b0010, 32_000: 0b0011,
                       88_200: 0b1000, 96_000: 0b1010, 176_400: 0b1100, 192_000: 0b1110}
    status = bytearray(24)
    status[0] = 0b0000_0100
    status[3] = frequency_codes.get(sample_rate, 0b0001)
    status[4] = 0b0000_0010
    return bits_of(bytes(status))


@dataclass(frozen=True)
class SubframeBits:
    """The bits of an IEC 60958 sub-frame an Audio Sample subpacket carries
    alongside the sample (SB6, Table 5-13)"""

    valid: int
    user: int
    channel_status: int
    parity: int


@dataclass(frozen=True)
class AudioSample:
    """One subpacket of a 2-channel (layout 0) Audio Sample packet"""

    left: int
    right: int
    left_bits: SubframeBits
    right_bits: SubframeBits


def read_audio_sample(subpacket: bytes) -> AudioSample:
    """Split an Audio Sample subpacket into its 24-bit left and right
    samples (as unsigned integers, time slots 4-27) and their V, U, C and P
    bits"""
    flags = subpacket[6]

    def side(shift: int) -> SubframeBits:
        return SubframeBits(flags >> shift & 1, flags >> shift + 1 & 1, flags >> shift + 2 & 1, flags >> shift + 3 & 1)

    return AudioSample(
        left=int.from_bytes(subpacket[0:3], "little"),
        right=int.from_bytes(subpacket[3:6], "little"),
        left_bits=side(0),
        right_bits=side(4),
    )


def even_parity_ok(sample: int, bits: SubframeBits) -> bool:
    """P makes the ones in time slots 4-31 (the sample, V, U, C and P) even"""
    return (sample.bit_count() + bits.valid + bits.user + bits.channel_status + bits.parity) % 2 == 0


#: The sample_present bits Table 7-7 allows in a layout 0 packet, by the
#: number of samples
SAMPLE_PRESENT = {0: 0b0000, 1: 0b0001, 2: 0b0011, 3: 0b0111, 4: 0b1111}

#: IEC 60958's frames per channel status block
BLOCK_FRAMES = 192


def signed_16(value: int) -> int:
    return value - (1 << 16) if value & 0x8000 else value


def check_null(packet: Packet):
    """A Null packet is all zeros (section 5.3.2)"""
    assert packet.header == bytes(3) and packet.body == bytes(28), f"Null packet {packet}"


def check_clock_regeneration(packet: Packet, n: int, cts: int):
    """An Audio Clock Regeneration packet (section 5.3.3) carries N and CTS
    in each of its four subpackets"""
    assert packet.header == bytes([AUDIO_CLOCK_REGENERATION, 0, 0])
    expected = bytes([0, cts >> 16, cts >> 8 & 0xFF, cts & 0xFF, n >> 16, n >> 8 & 0xFF, n & 0xFF])
    for subpacket in packet.subpackets:
        assert subpacket == expected, f"Audio Clock Regeneration subpacket {subpacket.hex()}, expected {expected.hex()}"


def check_infoframe(packet: Packet, frame_type: int, version: int, data: bytes):
    """An InfoFrame packet (section 5.3.5): its type, version and length,
    its checksum, its data bytes, and zeros after them"""
    assert packet.header == bytes([frame_type, version, len(data)]), f"InfoFrame header {packet.header.hex()}"
    assert infoframe_checksum_ok(packet), f"InfoFrame {frame_type:#04x}'s checksum is wrong"
    assert packet.body[1:len(data) + 1] == data, f"InfoFrame {frame_type:#04x} data {packet.body[1:len(data) + 1].hex()}"
    assert packet.body[len(data) + 1:] == bytes(27 - len(data))


def check_audio_samples(packet: Packet, status: list[int], frame: int) -> tuple[list[tuple[int, int]], int]:
    """Check a 2-channel Audio Sample packet (sections 5.3.4 and 7.6) whose
    first sample is IEC 60958 frame `frame` of its channel status block:
    layout 0, a sample_present pattern Table 7-7 allows, no flat samples,
    B set only for frame 0, 16-bit samples in time slots 12-27, valid, no
    user data, the block's channel status bits and even parity. Return the
    samples, `(left, right)`, and the frame after them."""
    assert packet.header[0] == AUDIO_SAMPLE
    assert packet.header[1] >> 4 == 0, "Layout 0, and reserved bits 0"
    present = packet.header[1] & 0xF
    count = {pattern: count for count, pattern in SAMPLE_PRESENT.items()}.get(present)
    assert count, f"sample_present {present:#06b}"
    assert packet.header[2] & 0xF == 0, "sample_flat"
    samples = []
    for k, subpacket in enumerate(packet.subpackets):
        block_start = packet.header[2] >> 4 + k & 1
        if k >= count:
            assert not block_start, f"B.{k} set for an empty subpacket"
            continue
        assert block_start == (frame == 0), f"B.{k} is {block_start} for frame {frame}"
        sample = read_audio_sample(subpacket)
        for value, bits in ((sample.left, sample.left_bits), (sample.right, sample.right_bits)):
            assert value & 0xFF == 0, "A 16-bit sample leaves time slots 4-11 0"
            assert (bits.valid, bits.user) == (0, 0), "V and U"
            assert bits.channel_status == status[frame], f"C in frame {frame}"
            assert even_parity_ok(value, bits), f"Parity in frame {frame}"
        samples.append((signed_16(sample.left >> 8), signed_16(sample.right >> 8)))
        frame = (frame + 1) % BLOCK_FRAMES
    return samples, frame
