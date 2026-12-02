"""The TMDS character code from the DVI 1.0 specification, as a reference for
the testbenches.

Characters are integers with `q_out[0]` in bit 0, the first bit sent on the
wire. `encode` follows the spec's encoding flowchart step for step, and
`decode` its decoder.
"""

#: The four control characters, by `(C1 << 1) | C0`
CONTROL_TOKENS = {
    0b00: 0b1101010100,
    0b01: 0b0010101011,
    0b10: 0b0101010100,
    0b11: 0b1010101011,
}


def minimize_transitions(data: int) -> int:
    """The first stage: `q_m`, 9 bits, with `q_m[8]` set for XOR, clear for
    XNOR. It picks whichever has fewer transitions."""
    use_xnor = data.bit_count() > 4 or (data.bit_count() == 4 and data & 1 == 0)
    q_m = data & 1
    for i in range(1, 8):
        bit = ((q_m >> (i - 1)) ^ (data >> i)) & 1
        q_m |= (bit ^ use_xnor) << i
    return q_m | (0 if use_xnor else 1) << 8


def encode(data: int, count: int) -> tuple[int, int]:
    """Encode a video byte, given the disparity so far (`Cnt(t-1)`, ones minus
    zeros sent). Return the character and the new disparity (`Cnt(t)`)."""
    q_m = minimize_transitions(data)
    q_m8 = q_m >> 8
    low = q_m & 0xFF
    n1 = low.bit_count()
    n0 = 8 - n1
    if count == 0 or n1 == n0:
        q_out = (low if q_m8 else low ^ 0xFF) | q_m8 << 8 | (1 - q_m8) << 9
        count += (n1 - n0) if q_m8 else (n0 - n1)
    elif (count > 0 and n1 > n0) or (count < 0 and n0 > n1):
        q_out = (low ^ 0xFF) | q_m8 << 8 | 1 << 9
        count += 2 * q_m8 + (n0 - n1)
    else:
        q_out = low | q_m8 << 8
        count += -2 * (1 - q_m8) + (n1 - n0)
    return q_out, count


def decode(character: int) -> tuple[str, int]:
    """Decode a character into `("control", C1C0)` or `("video", byte)`."""
    for control, token in CONTROL_TOKENS.items():
        if character == token:
            return "control", control
    low = character & 0xFF
    if character >> 9 & 1:
        low ^= 0xFF
    data = low & 1
    for i in range(1, 8):
        bit = ((low >> i) ^ (low >> (i - 1))) & 1
        data |= (bit if character >> 8 & 1 else bit ^ 1) << i
    return "video", data
