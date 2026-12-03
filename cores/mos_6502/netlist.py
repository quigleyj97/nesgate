"""Compare the CPU with the transistor-level netlist of a real 6502.

rustic6502 (https://github.com/quigleyj97/rustic6502) simulates the Visual6502
netlist at the transistor level, and records any of its nodes every
half-cycle. `NetlistComparison` runs the same memory image on the netlist and
on the CPU, and compares them cycle by cycle, from the pins down to the
control lines:

- Every bus cycle on the pins: address, R/W, data and SYNC.
- The control lines from the random logic (`CONTROL_LINES`), at the end of
  both phases.
- The internal buses (`BUSES`) at the end of Phi1. The netlist precharges them
  during Phi2, which this core doesn't model the same way.
- A, X, Y, S and P (`REGISTERS`) at the end of the cycle after each opcode
  fetch, once the previous instruction has retired.

The netlist names its control lines after the same mnemonics as this core's
signals (its `dpc6_SBS` is `SB/S`, `load_SB_S` here), so they compare one to
one. A few aren't compared: the flags' load lines (`DB/P`, `IR5/C` and so on),
which the netlist doesn't name, and the program counter's carries `PCLC` and
`PCHC`, which aren't control lines (the address pins check the PC).

`PinChange`s drive the input pins of both the same way, half-cycle by
half-cycle, to compare interrupts, stalls and resets.

rustic6502 is optional, so tests check `available()` first. It may not match
the real chip on ANE (0x8B) and LXA (0xAB), whose results depend on analog
effects, so those two opcodes aren't compared.
"""

import random
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cores.mos_6502.harness import (
    IRQ_VECTOR,
    NMI_VECTOR,
    RESET_VECTOR,
    BusCycle,
    Mos6502Harness,
)

if TYPE_CHECKING:
    from mos_6502 import Mos6502 as DUT

# region Signals

#: Each control line in the netlist, and the signal in `mos_6502` it matches,
#: with True for a netlist node that's active-low. The signals are all
#: active-high.
CONTROL_LINES: dict[str, tuple[str, bool]] = {
    "dpc0_YSB": ("output_enable_Y_SB", False),
    "dpc1_SBY": ("load_SB_Y", False),
    "dpc2_XSB": ("output_enable_X_SB", False),
    "dpc3_SBX": ("load_SB_X", False),
    "dpc4_SSB": ("output_enable_S_SB", False),
    "dpc5_SADL": ("output_enable_S_ADL", False),
    "dpc6_SBS": ("load_SB_S", False),
    "dpc7_SS": ("RLC.refresh_S_S", False),
    "dpc8_nDBADD": ("load_NDB_ADD", False),
    "dpc9_DBADD": ("load_DB_ADD", False),
    "dpc10_ADLADD": ("load_ADL_ADD", False),
    "dpc11_SBADD": ("load_SB_ADD", False),
    "dpc12_0ADD": ("load_0_ADD", False),
    "dpc13_ORS": ("enable_ORS", False),
    "dpc14_SRS": ("enable_SRS", False),
    "dpc15_ANDS": ("enable_ANDS", False),
    "dpc16_EORS": ("enable_EORS", False),
    "dpc17_SUMS": ("enable_SUMS", False),
    "dpc18_#DAA": ("decimal_add_DAA", True),
    "dpc19_ADDSB7": ("output_enable_ADD_SB_7", False),
    "dpc20_ADDSB06": ("output_enable_ADD_SB_0_6", False),
    "dpc21_ADDADL": ("output_enable_ADD_ADL", False),
    "dpc22_#DSA": ("RLC.decimal_subtract_DSA", True),
    "dpc23_SBAC": ("load_SB_AC", False),
    "dpc24_ACSB": ("output_enable_AC_SB", False),
    "dpc25_SBDB": ("connect_SB_DB", False),
    "dpc26_ACDB": ("output_enable_AC_DB", False),
    "dpc27_SBADH": ("connect_SB_ADH", False),
    "dpc28_0ADH0": ("clear_0_ADH0", False),
    "dpc29_0ADH17": ("clear_0_ADH_1_7", False),
    "dpc30_ADHPCH": ("load_ADH_PCH", False),
    "dpc31_PCHPCH": ("load_PCH_PCH", False),
    "dpc32_PCHADH": ("output_enable_PCH_ADH", False),
    "dpc33_PCHDB": ("output_enable_PCH_DB", False),
    "dpc36_#IPC": ("increment_pc_I_PC", True),
    "dpc37_PCLDB": ("output_enable_PCL_DB", False),
    "dpc38_PCLADL": ("output_enable_PCL_ADL", False),
    "dpc39_PCLPCL": ("load_PCL_PCL", False),
    "dpc40_ADLPCL": ("load_ADL_PCL", False),
    "dpc41_DL/ADL": ("output_enable_DL_ADL", False),
    "dpc42_DL/ADH": ("output_enable_DL_ADH", False),
    "dpc43_DL/DB": ("output_enable_DL_DB", False),
    "dpc-1_ADL/ABL": ("load_ADL_ABL", False),
    "dpc-2_ADH/ABH": ("load_ADH_ABH", False),
    "0/ADL0": ("clear_0_ADL0", False),
    "0/ADL1": ("clear_0_ADL1", False),
    "0/ADL2": ("clear_0_ADL2", False),
    "fetch": ("FETCH", False),
}

#: Each internal bus: the prefix of its nodes in the netlist (bit 0 is
#: `<prefix>0`), and its signal in `mos_6502`
BUSES: dict[str, tuple[str, str]] = {
    "SB": ("sb", "bus_SB"),
    "DB": ("idb", "bus_DB"),
    "ADL": ("adl", "bus_ADL"),
    "ADH": ("adh", "DP.databus_ADH"),
}

#: Each register: the prefix of its nodes in the netlist, and its signal in
#: `mos_6502`
REGISTERS: dict[str, tuple[str, str]] = {
    "A": ("a", "DP.ACC.register_data"),
    "X": ("x", "DP.X_REG.register_data"),
    "Y": ("y", "DP.Y_REG.register_data"),
    "S": ("s", "DP.S_REG.register_value"),
    "P": ("p", "DP.P_REG.register_data"),
}

#: The bits of P that are flags (N, V, D, I, Z and C). B and bit 5 only exist
#: on the stack.
P_FLAGS = (0, 1, 2, 3, 6, 7)
P_MASK = sum(1 << bit for bit in P_FLAGS)
D_FLAG = 0x08

#: The opcode table, a row of 16 per high nibble
_OPCODE_ROWS = (
    "BRK ORA JAM SLO NOP ORA ASL SLO PHP ORA ASL ANC NOP ORA ASL SLO",
    "BPL ORA JAM SLO NOP ORA ASL SLO CLC ORA NOP SLO NOP ORA ASL SLO",
    "JSR AND JAM RLA BIT AND ROL RLA PLP AND ROL ANC BIT AND ROL RLA",
    "BMI AND JAM RLA NOP AND ROL RLA SEC AND NOP RLA NOP AND ROL RLA",
    "RTI EOR JAM SRE NOP EOR LSR SRE PHA EOR LSR ALR JMP EOR LSR SRE",
    "BVC EOR JAM SRE NOP EOR LSR SRE CLI EOR NOP SRE NOP EOR LSR SRE",
    "RTS ADC JAM RRA NOP ADC ROR RRA PLA ADC ROR ARR JMP ADC ROR RRA",
    "BVS ADC JAM RRA NOP ADC ROR RRA SEI ADC NOP RRA NOP ADC ROR RRA",
    "NOP STA NOP SAX STY STA STX SAX DEY NOP TXA ANE STY STA STX SAX",
    "BCC STA JAM SHA STY STA STX SAX TYA STA TXS TAS SHY STA SHX SHA",
    "LDY LDA LDX LAX LDY LDA LDX LAX TAY LDA TAX LXA LDY LDA LDX LAX",
    "BCS LDA JAM LAX LDY LDA LDX LAX CLV LDA TSX LAS LDY LDA LDX LAX",
    "CPY CMP NOP DCP CPY CMP DEC DCP INY CMP DEX SBX CPY CMP DEC DCP",
    "BNE CMP JAM DCP NOP CMP DEC DCP CLD CMP NOP DCP NOP CMP DEC DCP",
    "CPX SBC NOP ISB CPX SBC INC ISB INX SBC NOP SBC CPX SBC INC ISB",
    "BEQ SBC JAM ISB NOP SBC INC ISB SED SBC NOP ISB NOP SBC INC ISB",
)
MNEMONICS = [name for row in _OPCODE_ROWS for name in row.split()]
assert len(MNEMONICS) == 0x100

#: ANE and LXA, whose results depend on analog effects that rustic6502 may
#: not reproduce
UNCOMPARED_OPCODES = (0x8B, 0xAB)
COMPARED_OPCODES = [op for op in range(0x100) if op not in UNCOMPARED_OPCODES]
#: The opcodes that use the adder with its decimal correction when D is set:
#: ADC, SBC, and the unofficial RRA, ISB, ARR and SBC ($EB)
DECIMAL_OPCODES = [op for op in range(0x100) if op & 0x61 == 0x61]


def opcode_name(opcode: int) -> str:
    """e.g. `BB_LAS`, for naming parametrized tests."""
    return f"{opcode:02X}_{MNEMONICS[opcode]}"


def _label(name: str) -> str:
    if name in CONTROL_LINES:
        return f"{CONTROL_LINES[name][0].split('.')[-1]} ({name})"
    return name


def _format(name: str, value: int | None) -> str:
    if value is None:
        return "X"
    return str(value) if name in CONTROL_LINES else f"{value:02X}"


# endregion

# region Stimulus

#: The input pins a stimulus can drive: the name rustic6502 knows each by, and
#: its port on `mos_6502`
PINS: dict[str, str] = {
    "res": "reset_pin_n_RES",
    "irq": "irq_pin_n_IRQ",
    "nmi": "nmi_pin_n_NMI",
    "rdy": "ready_pin_RDY",
}


@dataclass(frozen=True)
class PinChange:
    """Sets an input pin to a level from the start of a half-cycle on,
    counting from the first opcode fetch after reset (half-cycle 0 is its
    Phi1). The level is the pin's, so 0 asserts /RES, /IRQ and /NMI.

    rustic6502 makes a change at `#T` once half-cycle T has settled, but the
    latches that are open during T still take the new level before the next
    clock edge. The CPU's latches only sample their inputs while their phase
    is high, so to match, the CPU gets the new level for all of half-cycle T.
    """

    half_cycle: int
    pin: str
    level: int


def stimulus_vcd(changes: Iterable[PinChange]) -> str:
    """The changes as a Value Change Dump, for rustic6502's `--stimulus`."""
    ordered = sorted(changes, key=lambda change: change.half_cycle)
    pins = sorted({change.pin for change in ordered})
    ids = {pin: chr(ord("!") + i) for i, pin in enumerate(pins)}
    lines = [f"$var wire 1 {ids[pin]} {pin} $end" for pin in pins] + ["$enddefinitions $end"]
    time = None
    for change in ordered:
        if change.half_cycle != time:
            time = change.half_cycle
            lines.append(f"#{time}")
        lines.append(f"{change.level}{ids[change.pin]}")
    return "\n".join(lines) + "\n"


# endregion

# region Sampling


@dataclass(frozen=True)
class CycleSample:
    """One CPU cycle, as seen on the pins and inside the chip."""

    bus: BusCycle
    #: Everything sampled at the end of each phase, by name: the control lines
    #: (active-high, by netlist node), plus the buses after Phi1 and the
    #: registers after Phi2. None for a signal that isn't 0 or 1.
    phi1: Mapping[str, int | None]
    phi2: Mapping[str, int | None]

    def phase(self, phase: int) -> Mapping[str, int | None]:
        return self.phi1 if phase == 1 else self.phi2


class NetlistError(RuntimeError):
    """rustic6502 didn't produce a trace that lines up with the CPU."""


def available() -> bool:
    """Whether rustic6502 is on the PATH."""
    return shutil.which("rustic6502") is not None


def _netlist_nodes() -> list[str]:
    nodes = ["clk0", "rw", "sync"]
    nodes += [f"ab{i}" for i in range(16)] + [f"db{i}" for i in range(8)]
    nodes += list(CONTROL_LINES)
    nodes += [f"{prefix}{i}" for prefix, _ in BUSES.values() for i in range(8)]
    for name, (prefix, _) in REGISTERS.items():
        nodes += [f"{prefix}{i}" for i in (P_FLAGS if name == "P" else range(8))]
    return nodes


def _bits(row: dict[str, int], prefix: str, bits: Iterable[int] = range(8)) -> int:
    return sum(row[f"{prefix}{i}"] << i for i in bits)


def run_netlist(
    memory: bytes, cycles: int, netlist: str | None = None, stimulus: Sequence[PinChange] = ()
) -> list[CycleSample]:
    """Reset the netlist into `memory` and run it for `cycles` cycles, from the
    first opcode fetch, while `stimulus` drives its input pins. `netlist` is a
    netlist file for rustic6502, or None for the 6502 built into it."""
    nodes = _netlist_nodes()
    with tempfile.TemporaryDirectory() as tmp:
        image, trace = Path(tmp) / "memory.bin", Path(tmp) / "trace.txt"
        image.write_bytes(memory)
        command = [
            "rustic6502", "run", "--load", f"0000:{image}", "--cycles", str(cycles),
            "--trace-node", ",".join(nodes), "--trace-format", "table", "--trace-out", str(trace),
        ]  # fmt: skip
        if netlist is not None:
            command += ["--netlist", netlist]
        if stimulus:
            vcd = Path(tmp) / "stimulus.vcd"
            vcd.write_text(stimulus_vcd(stimulus))
            command += ["--stimulus", str(vcd)]
        result = subprocess.run(command, check=False, capture_output=True, text=True)
        if result.returncode != 0:
            raise NetlistError(f"rustic6502 failed:\n{result.stderr}")
        lines = trace.read_text().splitlines()

    names = lines[0].lstrip("# ").split()[1:]
    rows = [dict(zip(names, map(int, line.split()[1:]))) for line in lines[1:]]
    # The trace starts right after reset, which should leave the chip at the
    # start of the first opcode fetch
    if rows[0]["clk0"] != 0:
        raise NetlistError("rustic6502's trace starts in Phi2, not at the start of a cycle")

    samples = []
    for phi1, phi2 in zip(rows[0::2], rows[1::2]):
        if phi1["clk0"] != 0 or phi2["clk0"] != 1:
            raise NetlistError("rustic6502's trace doesn't alternate between Phi1 and Phi2")
        bus = BusCycle(_bits(phi2, "ab", range(16)), bool(phi2["rw"]), _bits(phi2, "db"), bool(phi2["sync"]))
        lines_1 = {name: phi1[name] ^ low for name, (_, low) in CONTROL_LINES.items()}
        lines_2 = {name: phi2[name] ^ low for name, (_, low) in CONTROL_LINES.items()}
        buses = {name: _bits(phi1, prefix) for name, (prefix, _) in BUSES.items()}
        registers = {
            name: _bits(phi2, prefix, P_FLAGS if name == "P" else range(8)) for name, (prefix, _) in REGISTERS.items()
        }
        samples.append(CycleSample(bus, lines_1 | buses, lines_2 | registers))
    return samples[:cycles]


def _handle(dut: "DUT", path: str) -> Any:
    # GHDL lowercases every name. Signals can be looked up in any case, but
    # instances only in lowercase.
    handle: Any = dut
    for part in path.lower().split("."):
        handle = getattr(handle, part)
    return handle


def _read(handle: Any) -> int | None:
    value = handle.value
    return int(value) if value.is_resolvable else None


# endregion

# region Comparison


@dataclass(frozen=True)
class Divergence:
    """Where the CPU first differs from the netlist."""

    cycle: int
    phase: int
    #: (name, the CPU's value, the netlist's value)
    differences: list[tuple[str, int | None, int | None]]


def first_divergence(
    cpu: list[CycleSample], netlist: list[CycleSample], compare_from: int, until: int
) -> Divergence | None:
    """Compare two runs over cycles [0, until). The pins are compared from the
    first cycle, and everything inside the chip from `compare_from`, once the
    registers have known values."""
    for cycle in range(until):
        ours, theirs = cpu[cycle], netlist[cycle]
        for phase in (1, 2):
            names: list[str] = []
            if cycle >= compare_from:
                names += CONTROL_LINES
                if phase == 1:
                    names += BUSES
                elif cycle > compare_from and netlist[cycle - 1].bus.sync:
                    names += REGISTERS
            mine, other = ours.phase(phase), theirs.phase(phase)
            differences = [(name, mine[name], other[name]) for name in names if mine[name] != other[name]]
            if phase == 2 and ours.bus != theirs.bus:
                differences.insert(0, ("bus cycle", None, None))
            if differences:
                return Divergence(cycle, phase, differences)
    return None


def describe(
    divergence: Divergence, cpu: list[CycleSample], netlist: list[CycleSample], compare_from: int, setup: str
) -> str:
    """A report of a divergence: where it happened, what differs, and the bus
    cycles around it."""
    cycle = divergence.cycle
    fetches = [i for i in range(cycle + 1) if netlist[i].bus.sync]
    where = f"cycle {cycle}, Phi{divergence.phase}"
    if fetches:
        fetch = netlist[fetches[-1]].bus
        step = cycle - fetches[-1]
        where += f", T+{step} of {fetch.data:02X} {MNEMONICS[fetch.data]} fetched from {fetch.address:04X}"
        # The previous instruction finishes during the first two cycles of the
        # next one
        if step <= 1 and len(fetches) > 1:
            previous = netlist[fetches[-2]].bus.data
            where += f", after {previous:02X} {MNEMONICS[previous]}"
    lines = [f"Diverged at {where} ({setup}):"]
    for name, ours, theirs in divergence.differences:
        if name == "bus cycle":
            lines.append(f"  bus cycle: {cpu[cycle].bus}, netlist {netlist[cycle].bus}")
        else:
            lines.append(f"  {_label(name)}: {_format(name, ours)}, netlist {_format(name, theirs)}")
    lines.append("Bus cycles:")
    for i in range(max(0, min(compare_from, cycle) - 1), min(len(cpu), cycle + 3)):
        marker = "!!" if i == cycle else "  "
        lines.append(f"  {marker} {i:3}: {cpu[i].bus!s:<16} netlist {netlist[i].bus}")
    return "\n".join(lines)


# endregion

# region Programs

NOP = 0xEA
#: Where `nop_image` points the NMI and IRQ/BRK vectors
HANDLER = 0x0300

#: Where every program starts. The prologue runs from here, and the code under
#: test follows it, at `CODE`.
ORIGIN = 0x0400


def prologue(a: int, x: int, y: int) -> list[int]:
    """Set S to $FF, then A, X and Y, then P from $01FF. The netlist and the
    CPU leave reset with different registers, so every program starts here."""
    return [
        0xA2, 0xFE,     # LDX #$FE
        0x9A,           # TXS
        0xA9, a,        # LDA #a
        0xA2, x,        # LDX #x
        0xA0, y,        # LDY #y
        0x28,           # PLP
    ]  # fmt: skip


CODE = ORIGIN + len(prologue(0, 0, 0))
#: How many cycles the prologue takes, so the opcode at `CODE` is fetched in
#: this cycle
PROLOGUE_CYCLES = 14


@dataclass(frozen=True)
class Setup:
    """The registers the prologue sets, for reports."""

    a: int
    x: int
    y: int
    p: int

    def __str__(self) -> str:
        return f"A={self.a:02X} X={self.x:02X} Y={self.y:02X} S=FF P={self.p:02X}"


def random_image(rng: random.Random, p: int, code: Iterable[int] = ()) -> tuple[bytes, Setup]:
    """64 KiB of random bytes, with the prologue at `ORIGIN` setting random A,
    X and Y and the given P, followed by `code` at `CODE`. Random bytes follow
    the code, and every address the code reaches holds random data."""
    return _with_program(bytearray(rng.randbytes(0x10000)), rng, p, code)


def nop_image(rng: random.Random, p: int, code: Iterable[int] = ()) -> tuple[bytes, Setup]:
    """Like `random_image`, but filled with NOPs instead of random bytes, and
    with the NMI and IRQ/BRK vectors pointing to `HANDLER`. Wherever the code
    jumps, branches, returns or takes an interrupt to, the CPU runs NOPs from
    there, so nothing after the code can change the result.

    The handler isn't at $EAEA, where every pointer read from the NOPs
    points, so that a store through one (`STA ($nn,X)`) can't replace it."""
    memory = bytearray([NOP] * 0x10000)
    for vector in (NMI_VECTOR, IRQ_VECTOR):
        memory[vector] = HANDLER & 0xFF
        memory[vector + 1] = HANDLER >> 8
    return _with_program(memory, rng, p, code)


def _with_program(memory: bytearray, rng: random.Random, p: int, code: Iterable[int]) -> tuple[bytes, Setup]:
    setup = Setup(rng.randrange(0x100), rng.randrange(0x100), rng.randrange(0x100), p)
    program = prologue(setup.a, setup.x, setup.y) + list(code)
    memory[ORIGIN : ORIGIN + len(program)] = bytes(program)
    memory[0x01FF] = p
    memory[RESET_VECTOR] = ORIGIN & 0xFF
    memory[RESET_VECTOR + 1] = ORIGIN >> 8
    return bytes(memory), setup


#: One opcode of each timing class, every branch, and the instructions that
#: change the stack or the I flag: what the stimulus tests run by default,
#: since an interrupt, stall or reset depends on where in which kind of
#: instruction it arrives
TIMING_OPCODES = [
    0xEA, 0x0A, 0xA9,  # NOP (implied), ASL A (accumulator), LDA # (immediate)
    0xA5, 0x85, 0xE6,  # zero page: read, write, read-modify-write
    0xB5, 0x95, 0xF6,  # zero page,X
    0xB6,  # LDX zero page,Y
    0xAD, 0x8D, 0xEE,  # absolute
    0xBD, 0x9D, 0xFE,  # absolute,X (a read takes a cycle more if it crosses a page)
    0xB9, 0x99,  # absolute,Y
    0xA1, 0x81,  # (zero page,X)
    0xB1, 0x91,  # (zero page),Y
    0x03, 0x13, 0x1B,  # SLO (zero page,X), (zero page),Y and absolute,Y: 8 and 7 cycles
    0x04, 0x1C,  # unofficial NOPs: zero page, absolute,X
    0x4C, 0x6C, 0x20, 0x60, 0x40, 0x00,  # JMP, JMP (indirect), JSR, RTS, RTI, BRK
    0x48, 0x08, 0x68, 0x28,  # PHA, PHP, PLA, PLP
    0x58, 0x78,  # CLI, SEI
    0x10, 0x30, 0x50, 0x70, 0x90, 0xB0, 0xD0, 0xF0,  # every branch
    0x02,  # JAM
]  # fmt: skip


def is_branch(opcode: int) -> bool:
    return opcode & 0x1F == 0x10


def instruction_length(opcode: int) -> int:
    """How many bytes an instruction takes, opcode included, from its
    addressing mode (the low 5 bits of the opcode, mostly). BRK counts as 1,
    though it skips the byte after it, and so does a JAM."""
    column = opcode & 0x1F
    if opcode == 0x20 or column in (0x0C, 0x0D, 0x0E, 0x0F, 0x19, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F):
        return 3
    if opcode in (0x00, 0x40, 0x60) or column in (0x08, 0x0A, 0x12, 0x18, 0x1A):
        return 1
    if column == 0x02 and opcode not in (0x82, 0xA2, 0xC2, 0xE2):
        return 1
    return 2


class NetlistComparison:
    """Runs programs on the CPU and on the netlist, and compares them."""

    #: How long `check_opcode` runs the netlist: the prologue, the longest
    #: instruction (8 cycles), the next opcode fetch and the cycle after it,
    #: and a few more. A JAM never ends, so it runs until here.
    OPCODE_CYCLES = 32

    def __init__(self, cpu: Mos6502Harness):
        self.cpu = cpu
        dut = cpu.dut
        self._lines = {name: _handle(dut, path) for name, (path, _) in CONTROL_LINES.items()}
        self._buses = {name: _handle(dut, path) for name, (_, path) in BUSES.items()}
        self._registers = {name: _handle(dut, path) for name, (_, path) in REGISTERS.items()}
        self._pins = {name: _handle(dut, port) for name, port in PINS.items()}
        #: The samples of the cycle running now, one per phase
        self._phases: list[dict[str, int | None]] = []
        #: Whether to sample the internal signals in the cycle running now
        self._sampling = False
        #: The stimulus of the run in progress, and the half-cycle that just
        #: ended (None outside `run_cpu`)
        self._stimulus: Sequence[PinChange] = ()
        self._half_cycle: int | None = None
        cpu.on_phase_end = self._phase_end

    @classmethod
    async def start(cls, dut: "DUT") -> "NetlistComparison":
        cpu = Mos6502Harness(dut)
        await cpu.start()
        return cls(cpu)

    def _phase_end(self, phase: int):
        self._phases.append(self._sample(phase) if self._sampling else {})
        if self._half_cycle is not None:
            self._half_cycle += 1
            self._drive(self._half_cycle + 1)

    def _drive(self, half_cycle: int):
        """Make the changes that take effect from the start of `half_cycle`."""
        for change in self._stimulus:
            if change.half_cycle == half_cycle:
                self._pins[change.pin].value = change.level

    def _sample(self, phase: int) -> dict[str, int | None]:
        sample = {name: _read(handle) for name, handle in self._lines.items()}
        if phase == 1:
            sample |= {name: _read(handle) for name, handle in self._buses.items()}
        else:
            sample |= {name: _read(handle) for name, handle in self._registers.items()}
            if sample["P"] is not None:
                sample["P"] &= P_MASK
        return sample

    async def run_cpu(
        self, memory: bytes, cycles: int, stimulus: Sequence[PinChange] = (), sample_from: int = 0
    ) -> list[CycleSample]:
        """Reset the CPU into `memory` and run it for `cycles` cycles, from the
        first opcode fetch, while `stimulus` drives its input pins. Its
        internal signals are sampled from cycle `sample_from` on; before that,
        each `CycleSample` only has the bus cycle."""
        cpu = self.cpu
        # The last run's stimulus can have left a pin asserted
        cpu.release_pins()
        cpu.memory = bytearray(memory)
        await cpu.reset()
        # Depending on what it was doing, the CPU can write to memory in the
        # cycles after /RES goes low. The netlist starts from power-on, so
        # restore the image to start both from the same memory.
        cpu.memory = bytearray(memory)
        self._stimulus = stimulus
        self._half_cycle = -1
        for change in stimulus:
            if change.half_cycle <= 0:
                self._pins[change.pin].value = change.level
        samples = []
        try:
            for cycle in range(cycles):
                self._sampling = cycle >= sample_from
                self._phases.clear()
                bus = await cpu.cycle()
                phi1, phi2 = self._phases
                samples.append(CycleSample(bus, phi1, phi2))
        finally:
            self._sampling = False
            self._half_cycle = None
            self._stimulus = ()
        return samples

    async def compare(
        self,
        memory: bytes,
        netlist: list[CycleSample],
        until: int,
        setup: str,
        stimulus: Sequence[PinChange] = (),
    ) -> str | None:
        """Run `memory` on the CPU, with the same stimulus as the netlist's
        run of it, and compare the two over cycles [0, until). Returns a report
        of the first divergence, or None."""
        code = _code_fetch(memory, netlist)
        cpu = await self.run_cpu(memory, until, stimulus, sample_from=code)
        divergence = first_divergence(cpu, netlist, code, until)
        if divergence is None:
            return None
        return describe(divergence, cpu, netlist, code, setup)

    async def check_opcode(self, opcode: int, seed: int, decimal: bool = False) -> str | None:
        """Run one opcode with random registers, operands and memory, and
        compare it with the netlist up to the end of the cycle after the next
        opcode fetch. Returns a report of the first divergence, or None.

        Odd seeds set N, V, Z, C and I, and even seeds clear them, so every
        branch is both taken and not taken. D is set only if `decimal` is.
        """
        rng = random.Random(opcode << 16 | seed)
        p = (0b1100_0111 if seed % 2 else 0) | (D_FLAG if decimal else 0)
        operands = [rng.randrange(0x100), rng.randrange(0x100)]
        memory, setup = random_image(rng, p, [opcode, *operands])

        netlist = run_netlist(memory, self.OPCODE_CYCLES)
        code = _code_fetch(memory, netlist)
        following = next((i for i in range(code + 1, len(netlist)) if netlist[i].bus.sync), None)
        until = len(netlist) if following is None else min(following + 2, len(netlist))
        return await self.compare(
            memory, netlist, until, f"seed {seed}, {setup}, operands {operands[0]:02X} {operands[1]:02X}"
        )

    async def check_program(self, seed: int, cycles: int) -> str | None:
        """Run a random program (the prologue, then random bytes) for `cycles`
        cycles, and compare it with the netlist. Returns a report of the first
        divergence, or None.

        The comparison stops at the fetch of an opcode it can't compare: ANE,
        LXA, or one in `DECIMAL_OPCODES` while D is set (the program can set D
        with SED, PLP or RTI).
        """
        rng = random.Random(seed)
        memory, setup = random_image(rng, rng.randrange(0x100) & ~D_FLAG)
        netlist = run_netlist(memory, cycles)
        code = _code_fetch(memory, netlist)
        until = len(netlist)
        for i in range(code, len(netlist) - 1):
            bus = netlist[i].bus
            if not bus.sync:
                continue
            decimal = any((netlist[j].phi2["P"] or 0) & D_FLAG for j in (i, i + 1))
            if bus.data in UNCOMPARED_OPCODES or (decimal and bus.data in DECIMAL_OPCODES):
                until = i + 1
                break
        return await self.compare(memory, netlist, until, f"program {seed}, {setup}")

    async def check_stimulus(
        self, opcode: int, seed: int, p: int, changes: Sequence[PinChange], cycles: int
    ) -> str | None:
        """Run one opcode, with random A, X, Y and operands and the given P,
        while `changes` drive the input pins, and compare it with the netlist
        for `cycles` cycles from the opcode's fetch. Each change's half-cycle
        counts from the start of that fetch, rather than from the start of
        the run. Returns a report of the first divergence, or None.

        Memory is full of NOPs (see `nop_image`), so after the opcode and its
        operands the CPU only runs NOPs, interrupt handlers included.
        """
        rng = random.Random(opcode << 16 | seed)
        operands = [rng.randrange(0x100) for _ in range(instruction_length(opcode) - 1)]
        memory, setup = nop_image(rng, p, [opcode, *operands])
        fetch = 2 * PROLOGUE_CYCLES
        stimulus = [PinChange(c.half_cycle + fetch, c.pin, c.level) for c in changes]
        netlist = run_netlist(memory, PROLOGUE_CYCLES + cycles, stimulus=stimulus)
        if _code_fetch(memory, netlist) != PROLOGUE_CYCLES:
            raise NetlistError(f"The prologue didn't take {PROLOGUE_CYCLES} cycles on the netlist")
        events = ", ".join(f"{c.pin}={c.level} at {c.half_cycle:+d}" for c in changes)
        return await self.compare(
            memory,
            netlist,
            len(netlist),
            f"seed {seed}, {setup}, operands [{' '.join(f'{b:02X}' for b in operands)}], {events}",
            stimulus,
        )


def _code_fetch(memory: bytes, netlist: list[CycleSample]) -> int:
    """The cycle that fetches the first opcode after the prologue. Checks that
    the netlist's trace starts at the first opcode fetch, as the CPU's does."""
    code = next((i for i, c in enumerate(netlist) if c.bus.sync and c.bus.address == CODE), None)
    if netlist[0].bus != BusCycle(ORIGIN, True, memory[ORIGIN], True) or code is None:
        raise NetlistError(
            f"rustic6502's trace doesn't start at the first opcode fetch, from {ORIGIN:04X}:\n"
            + "\n".join(f"  {i:3}: {c.bus}" for i, c in enumerate(netlist[:16]))
        )
    return code


# endregion
