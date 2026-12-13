"""Low-speed USB signalling, as the USB 2.0 specification defines it, for the
USB host core's testbenches.

Section numbers are the specification's. A packet goes on the wire as:

- SYNC: seven zeros and a one (section 7.1.10);
- the PID byte: the 4-bit PID, then its complement (section 8.3.1);
- the rest by the PID's type (section 8.4): a token's 7-bit address, 4-bit
  endpoint and CRC5, a data packet's bytes and CRC16, or nothing for a
  handshake.

Every field goes out low bit first, but a CRC goes out inverted and high bit
first (section 8.3.5). Then bit stuffing puts a zero after every six ones in a
row, counting from SYNC's last bit (section 7.1.9), NRZI turns each zero into
a change of the line between J and K (section 7.1.8), and the packet ends with
SE0 for two bit times and J for one (section 7.1.13.2). At low speed, J is D-
high and K is D+ high (section 7.1.7.1, Table 7-2).
"""

from dataclasses import dataclass
from enum import IntEnum

#: Low speed's bit rate, in bits a second (section 7.1.11)
BIT_RATE = 1_500_000

J = "J"
K = "K"
SE0 = "SE0"
#: Each line state's (D+, D-) at low speed
LEVELS = {J: (0, 1), K: (1, 0), SE0: (0, 0)}

SYNC = [0, 0, 0, 0, 0, 0, 0, 1]
#: The EOP after a packet's last bit (or on its own, a keep-alive)
EOP = [SE0, SE0, J]


class Pid(IntEnum):
    """Packet IDs (section 8.3.1, Table 8-1)"""

    OUT = 0b0001
    IN = 0b1001
    SOF = 0b0101
    SETUP = 0b1101
    DATA0 = 0b0011
    DATA1 = 0b1011
    ACK = 0b0010
    NAK = 0b1010
    STALL = 0b1110


TOKENS = (Pid.OUT, Pid.IN, Pid.SETUP)
DATA = (Pid.DATA0, Pid.DATA1)
HANDSHAKES = (Pid.ACK, Pid.NAK, Pid.STALL)

#: The generator polynomials without their highest term, and the remainders a
#: checker ends with when nothing went wrong (sections 8.3.5.1 and 8.3.5.2)
CRC5_POLYNOMIAL = 0b00101
CRC5_RESIDUAL = 0b01100
CRC16_POLYNOMIAL = 0b1000000000000101
CRC16_RESIDUAL = 0b1000000000001101


def bits_of(data: bytes | list[int], width: int = 8) -> list[int]:
    """Each value's bits, low bit first, as they go on the wire"""
    return [(value >> i) & 1 for value in data for i in range(width)]


def bytes_of(bits: list[int]) -> bytes:
    """The bytes of whole groups of 8 bits, low bit first"""
    return bytes(sum(bit << i for i, bit in enumerate(bits[n:n + 8])) for n in range(0, len(bits) - 7, 8))


def crc_remainder(bits: list[int], width: int, polynomial: int) -> int:
    """The remainder after `bits`, as section 8.3.5 describes it: seeded with
    ones, and for each bit, the remainder's high bit XOR the data bit says
    whether to XOR in the polynomial after shifting the remainder left"""
    mask = (1 << width) - 1
    remainder = mask
    for bit in bits:
        feedback = (remainder >> (width - 1)) ^ bit
        remainder = (remainder << 1) & mask
        if feedback:
            remainder ^= polynomial
    return remainder


def crc_bits(bits: list[int], width: int, polynomial: int) -> list[int]:
    """The CRC field after `bits`: the remainder inverted, high bit first"""
    remainder = crc_remainder(bits, width, polynomial) ^ ((1 << width) - 1)
    return [(remainder >> i) & 1 for i in reversed(range(width))]


def pid_bits(pid: int) -> list[int]:
    return bits_of([pid | ((pid ^ 0xF) << 4)])


def token(pid: Pid, address: int, endpoint: int) -> list[int]:
    """A token packet's bits, from the PID to the CRC5"""
    fields = bits_of([address], 7) + bits_of([endpoint], 4)
    return pid_bits(pid) + fields + crc_bits(fields, 5, CRC5_POLYNOMIAL)


def data_packet(pid: Pid, data: bytes) -> list[int]:
    """A data packet's bits, from the PID to the CRC16"""
    fields = bits_of(data)
    return pid_bits(pid) + fields + crc_bits(fields, 16, CRC16_POLYNOMIAL)


def handshake(pid: Pid) -> list[int]:
    return pid_bits(pid)


def stuff(bits: list[int]) -> list[int]:
    """`bits` with a zero after every six ones in a row, even at the end"""
    out = []
    ones = 0
    for bit in bits:
        out.append(bit)
        ones = ones + 1 if bit else 0
        if ones == 6:
            out.append(0)
            ones = 0
    return out


def nrzi(bits: list[int], level: str = J) -> list[str]:
    """The line states for `bits`, starting from `level`: a zero changes the
    line, a one leaves it"""
    states = []
    for bit in bits:
        if not bit:
            level = K if level == J else J
        states.append(level)
    return states


def wire(packet: list[int]) -> list[str]:
    """A packet's line states, one per bit time, from SYNC to the EOP's J"""
    return nrzi(stuff(SYNC + packet)) + EOP


@dataclass
class Packet:
    """A packet off the wire"""

    pid: int
    #: The bytes after the PID byte, CRC and all
    body: bytes
    #: Whether the PID's check bits and the CRC are right
    ok: bool

    @property
    def data(self) -> bytes:
        """A data packet's data, without its CRC"""
        return self.body[:-2]

    @property
    def address(self) -> int:
        return self.body[0] & 0x7F

    @property
    def endpoint(self) -> int:
        return ((self.body[0] >> 7) | (self.body[1] << 1)) & 0xF


class DecodeError(Exception):
    pass


def decode(states: list[str]) -> Packet:
    """Decode a packet from its line states, one per bit time, from SYNC's
    first K to the end of the EOP's SE0, as a receiver does"""
    if SE0 not in states:
        raise DecodeError("no EOP")
    end = states.index(SE0)
    if states[end:end + 2] != [SE0, SE0]:
        raise DecodeError(f"EOP SE0 isn't 2 bit times: {states[end:]}")
    level = J
    bits = []
    for state in states[:end]:
        bits.append(1 if state == level else 0)
        level = state
    # Unstuff, counting from SYNC's last bit
    unstuffed = []
    ones = 0
    skip = False
    for bit in bits:
        if skip:
            if bit:
                raise DecodeError("stuffing error")
            skip = False
            ones = 0
            continue
        unstuffed.append(bit)
        ones = ones + 1 if bit else 0
        if ones == 6:
            skip = True
    if unstuffed[:8] != SYNC:
        raise DecodeError(f"bad SYNC: {unstuffed[:8]}")
    body_bits = unstuffed[8:]
    if len(body_bits) % 8 or not body_bits:
        raise DecodeError(f"{len(body_bits)} bits isn't whole bytes")
    pid_byte = bytes_of(body_bits[:8])[0]
    pid = pid_byte & 0xF
    ok = pid_byte >> 4 == pid ^ 0xF
    rest = body_bits[8:]
    if pid in TOKENS:
        ok = ok and len(rest) == 16 and crc_remainder(rest, 5, CRC5_POLYNOMIAL) == CRC5_RESIDUAL
    elif pid in DATA:
        ok = ok and len(rest) >= 16 and crc_remainder(rest, 16, CRC16_POLYNOMIAL) == CRC16_RESIDUAL
    return Packet(pid, bytes_of(rest), ok)


def runs_to_bits(runs: list[tuple[str, int]], clocks_per_bit: float) -> tuple[list[str], float]:
    """Turn runs of line states (each state and how many clocks it lasted)
    into one state per bit time. Also returns the furthest any run's end was
    from a whole number of bit times after the first run's start, in clocks."""
    states = []
    elapsed = 0
    worst = 0.0
    for state, clocks in runs:
        elapsed += clocks
        bits_so_far = round(elapsed / clocks_per_bit)
        worst = max(worst, abs(elapsed - bits_so_far * clocks_per_bit))
        states.extend([state] * (bits_so_far - len(states)))
    return states, worst
