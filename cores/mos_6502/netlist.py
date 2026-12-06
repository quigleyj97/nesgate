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

Each of these is a `Probe`: some netlist nodes, and the signal they match. The
netlist names its control lines after the same mnemonics as this core's
signals (its `dpc6_SBS` is `SB/S`, `load_SB_S` here), so they compare one to
one. A few aren't compared: the flags' load lines (`DB/P`, `IR5/C` and so on),
which the netlist doesn't name, and the program counter's carries `PCLC` and
`PCHC`, which aren't control lines (the address pins check the PC).

A chip built around the 6502 reuses all of this with its own netlist, the
CPU's probes under its instance label (`Probe.under`), and probes of its own:
see `cores/ricoh_2a03/netlist.py`.

`PinChange`s drive the input pins of both the same way, half-cycle by
half-cycle, to compare interrupts, stalls and resets.

rustic6502 is optional, so tests check `available()` first. It may not match
the real chip on ANE (0x8B) and LXA (0xAB), whose results depend on analog
effects, so those two opcodes aren't compared.

Set NETLIST_SURVEY=1 to keep comparing after the first divergence, and list
every signal that diverged anywhere in the run in the report. Set
NETLIST_TRACE to a comma-separated list of probe names to list their values
on both, phase by phase, in the report: from 16 cycles before the divergence,
or from cycle NETLIST_TRACE_FROM.
"""

import os
import random
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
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


@dataclass(frozen=True)
class Probe:
    """A signal compared between the netlist and the HDL: some nodes of the
    netlist, and the HDL signal they match."""

    #: Its name in the netlist, for reports: a node's name, or the prefix its
    #: nodes share
    name: str
    #: The HDL signal, as a dotted path from the toplevel through instance
    #: labels
    path: str
    #: The netlist's nodes, bit 0 first: names, or numbers for unnamed nodes.
    #: None for a bit the netlist has no node for, which isn't compared.
    nodes: tuple[str | None, ...]
    #: Whether the nodes are active-low. The HDL's signals are all
    #: active-high.
    active_low: bool = False
    #: The phases it's compared at the end of
    phases: tuple[int, ...] = (1, 2)
    #: The phases it's also compared at the end of in a write cycle that
    #: follows a read (the netlist's R/W low, after a cycle with it high)
    write_phases: tuple[int, ...] = ()
    #: Whether it's only compared at the end of the cycle after an opcode
    #: fetch, once the previous instruction has retired
    retired: bool = False

    @property
    def mask(self) -> int:
        """The bits of the HDL signal that are compared."""
        return sum(1 << bit for bit, node in enumerate(self.nodes) if node is not None)

    @property
    def label(self) -> str:
        return f"{self.path} ({self.name})"

    def format(self, value: int | None) -> str:
        if value is None:
            return "X"
        if len(self.nodes) == 1:
            return str(value)
        return f"{value:0{(len(self.nodes) + 3) // 4}X}"

    def under(self, instance: str) -> "Probe":
        """This probe, for an HDL toplevel that has this one's as `instance`."""
        return replace(self, path=f"{instance}.{self.path}")


def line(node: str, path: str, active_low: bool = False, phases: tuple[int, ...] = (1, 2)) -> Probe:
    """A probe of one node."""
    return Probe(node, path, (node,), active_low, phases)


def vector(
    prefix: str, width: int, path: str, active_low: bool = False, phases: tuple[int, ...] = (1, 2)
) -> Probe:
    """A probe of the nodes `<prefix>0` to `<prefix><width - 1>`."""
    return Probe(prefix, path, tuple(f"{prefix}{i}" for i in range(width)), active_low, phases)


#: Each control line in the netlist, and the signal in `mos_6502` it matches.
#: The netlist's `#DAA`, `#DSA` and `#IPC` are active-low.
CONTROL_LINES: list[Probe] = [
    line("dpc0_YSB", "output_enable_Y_SB"),
    line("dpc1_SBY", "load_SB_Y"),
    line("dpc2_XSB", "output_enable_X_SB"),
    line("dpc3_SBX", "load_SB_X"),
    line("dpc4_SSB", "output_enable_S_SB"),
    line("dpc5_SADL", "output_enable_S_ADL"),
    line("dpc6_SBS", "load_SB_S"),
    line("dpc7_SS", "RLC.refresh_S_S"),
    line("dpc8_nDBADD", "load_NDB_ADD"),
    line("dpc9_DBADD", "load_DB_ADD"),
    line("dpc10_ADLADD", "load_ADL_ADD"),
    line("dpc11_SBADD", "load_SB_ADD"),
    line("dpc12_0ADD", "load_0_ADD"),
    line("dpc13_ORS", "enable_ORS"),
    line("dpc14_SRS", "enable_SRS"),
    line("dpc15_ANDS", "enable_ANDS"),
    line("dpc16_EORS", "enable_EORS"),
    line("dpc17_SUMS", "enable_SUMS"),
    line("dpc18_#DAA", "decimal_add_DAA", active_low=True),
    line("dpc19_ADDSB7", "output_enable_ADD_SB_7"),
    line("dpc20_ADDSB06", "output_enable_ADD_SB_0_6"),
    line("dpc21_ADDADL", "output_enable_ADD_ADL"),
    line("dpc22_#DSA", "RLC.decimal_subtract_DSA", active_low=True),
    line("dpc23_SBAC", "load_SB_AC"),
    line("dpc24_ACSB", "output_enable_AC_SB"),
    line("dpc25_SBDB", "connect_SB_DB"),
    line("dpc26_ACDB", "output_enable_AC_DB"),
    line("dpc27_SBADH", "connect_SB_ADH"),
    line("dpc28_0ADH0", "clear_0_ADH0"),
    line("dpc29_0ADH17", "clear_0_ADH_1_7"),
    line("dpc30_ADHPCH", "load_ADH_PCH"),
    line("dpc31_PCHPCH", "load_PCH_PCH"),
    line("dpc32_PCHADH", "output_enable_PCH_ADH"),
    line("dpc33_PCHDB", "output_enable_PCH_DB"),
    line("dpc36_#IPC", "increment_pc_I_PC", active_low=True),
    line("dpc37_PCLDB", "output_enable_PCL_DB"),
    line("dpc38_PCLADL", "output_enable_PCL_ADL"),
    line("dpc39_PCLPCL", "load_PCL_PCL"),
    line("dpc40_ADLPCL", "load_ADL_PCL"),
    line("dpc41_DL/ADL", "output_enable_DL_ADL"),
    line("dpc42_DL/ADH", "output_enable_DL_ADH"),
    line("dpc43_DL/DB", "output_enable_DL_DB"),
    # The 6502's netlist also calls these dpc-1 and dpc-2; the 2A03's doesn't
    line("ADL/ABL", "load_ADL_ABL"),
    line("ADH/ABH", "load_ADH_ABH"),
    line("0/ADL0", "clear_0_ADL0"),
    line("0/ADL1", "clear_0_ADL1"),
    line("0/ADL2", "clear_0_ADL2"),
    line("fetch", "FETCH"),
]

#: The internal buses, compared at the end of Phi1
BUSES: list[Probe] = [
    vector("sb", 8, "bus_SB", phases=(1,)),
    vector("idb", 8, "bus_DB", phases=(1,)),
    vector("adl", 8, "bus_ADL", phases=(1,)),
    vector("adh", 8, "DP.databus_ADH", phases=(1,)),
]

#: The bits of P that are flags (N, V, D, I, Z and C). B and bit 5 only exist
#: on the stack.
P_FLAGS = (0, 1, 2, 3, 6, 7)
D_FLAG = 0x08


def _register(prefix: str, path: str, bits: Iterable[int] = range(8)) -> Probe:
    nodes = tuple(f"{prefix}{i}" if i in bits else None for i in range(8))
    return Probe(prefix, path, nodes, phases=(2,), retired=True)


#: The registers, compared once each instruction retires
REGISTERS: list[Probe] = [
    _register("a", "DP.ACC.register_data"),
    _register("x", "DP.X_REG.register_data"),
    _register("y", "DP.Y_REG.register_data"),
    _register("s", "DP.S_REG.register_value"),
    _register("p", "DP.P_REG.register_data", P_FLAGS),
]

#: Everything compared inside the CPU
CPU_PROBES: list[Probe] = CONTROL_LINES + BUSES + REGISTERS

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


class _Phase(Mapping[str, int]):
    """The end of one phase in the netlist's trace: each probe's value,
    decoded from the nodes when it's looked up. (A long trace has too many
    values to decode them all up front.)"""

    __slots__ = ("_bits", "_columns")

    def __init__(self, bits: str, columns: Mapping[str, tuple[tuple[tuple[int, int], ...], int]]):
        #: Each node's level, one character per node
        self._bits = bits
        #: For each probe: (column, bit) for each of its nodes, and the bits
        #: to invert
        self._columns = columns

    def __getitem__(self, name: str) -> int:
        pairs, invert = self._columns[name]
        bits = self._bits
        value = 0
        for column, bit in pairs:
            if bits[column] == "1":
                value |= 1 << bit
        return value ^ invert

    def __iter__(self) -> Iterator[str]:
        return iter(self._columns)

    def __len__(self) -> int:
        return len(self._columns)


@dataclass(frozen=True)
class CycleSample:
    """One cycle of the netlist, as seen on the pins and inside the chip."""

    bus: BusCycle
    #: Each probe's value at the end of each phase, by name
    phi1: Mapping[str, int]
    phi2: Mapping[str, int]

    def phase(self, phase: int) -> Mapping[str, int]:
        return self.phi1 if phase == 1 else self.phi2


class NetlistError(RuntimeError):
    """rustic6502 didn't produce a trace that lines up with the CPU."""


def available() -> bool:
    """Whether rustic6502 is on the PATH."""
    return shutil.which("rustic6502") is not None


def run_netlist(
    memory: bytes,
    cycles: int,
    netlist: str | None = None,
    stimulus: Sequence[PinChange] = (),
    probes: Sequence[Probe] = CPU_PROBES,
    sync: Sequence[str] = ("sync",),
) -> list[CycleSample]:
    """Reset the netlist into `memory` and run it for `cycles` cycles, from the
    first opcode fetch, while `stimulus` drives its input pins, and trace the
    pins and `probes`. `netlist` is a netlist file for rustic6502, or None for
    the 6502 built into it. The bus cycles' SYNC is the AND of the `sync`
    nodes."""
    pins = ["clk0", "rw", *sync, *(f"ab{i}" for i in range(16)), *(f"db{i}" for i in range(8))]
    probed = [node for probe in probes for node in probe.nodes if node is not None]
    nodes = list(dict.fromkeys(pins + probed))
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
    # rustic6502 names an unnamed node by its number, as `n<number>`
    column = {name: i for i, name in enumerate(names)}
    column |= {node: column[f"n{node}"] for node in nodes if node.isdigit()}
    # Each half-cycle is its number, then a 0 or 1 per node, all separated by
    # single spaces
    rows = [line.split(" ", 1)[1][::2] for line in lines[1:]]
    if any(len(row) != len(names) for row in rows[:2]):
        raise NetlistError("rustic6502's trace isn't a table of single digits")
    columns = {
        probe.name: (
            tuple((column[node], bit) for bit, node in enumerate(probe.nodes) if node is not None),
            probe.mask if probe.active_low else 0,
        )
        for probe in probes
    }

    def bits(row: str, prefix: str, width: int) -> int:
        return sum((row[column[f"{prefix}{i}"]] == "1") << i for i in range(width))

    clock, rw = column["clk0"], column["rw"]
    syncs = [column[node] for node in sync]
    # The trace starts right after reset, which should leave the chip at the
    # start of the first opcode fetch
    if rows[0][clock] != "0":
        raise NetlistError("rustic6502's trace starts in Phi2, not at the start of a cycle")
    samples = []
    for phi1, phi2 in zip(rows[0::2], rows[1::2]):
        if phi1[clock] != "0" or phi2[clock] != "1":
            raise NetlistError("rustic6502's trace doesn't alternate between Phi1 and Phi2")
        bus = BusCycle(
            bits(phi2, "ab", 16), phi2[rw] == "1", bits(phi2, "db", 8), all(phi2[i] == "1" for i in syncs)
        )
        samples.append(CycleSample(bus, _Phase(phi1, columns), _Phase(phi2, columns)))
    return samples[:cycles]


def _handle(dut: Any, path: str) -> Any:
    # GHDL lowercases every name. Signals can be looked up in any case, but
    # instances only in lowercase.
    handle = dut
    for part in path.lower().split("."):
        handle = handle[part]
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
    #: (probe name, or "bus cycle"; the CPU's value; the netlist's value)
    differences: list[tuple[str, int | None, int | None]]


@dataclass
class _Survey:
    """Where one signal diverged, over a whole run."""

    cycle: int
    phase: int
    ours: int | None
    theirs: int | None
    count: int = 1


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


def random_image(
    rng: random.Random, p: int, code: Iterable[int] = (), head: Sequence[int] = ()
) -> tuple[bytes, Setup]:
    """64 KiB of random bytes, with the prologue at `ORIGIN` setting random A,
    X and Y and the given P, followed by `code` at `CODE`. Random bytes follow
    the code, and every address the code reaches holds random data.

    A chip with more state than the CPU's can run `head` first, at `ORIGIN`,
    to set it up: then the prologue and the code follow it, `len(head)` bytes
    further on."""
    return _with_program(bytearray(rng.randbytes(0x10000)), rng, p, code, head)


def nop_image(
    rng: random.Random, p: int, code: Iterable[int] = (), head: Sequence[int] = ()
) -> tuple[bytes, Setup]:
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
    return _with_program(memory, rng, p, code, head)


def _with_program(
    memory: bytearray, rng: random.Random, p: int, code: Iterable[int], head: Sequence[int] = ()
) -> tuple[bytes, Setup]:
    setup = Setup(rng.randrange(0x100), rng.randrange(0x100), rng.randrange(0x100), p)
    program = list(head) + prologue(setup.a, setup.x, setup.y) + list(code)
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
    """Runs programs on the CPU and on the netlist, and compares them.

    The CPU runs in step with the netlist's trace, and each phase is compared
    as it ends, so a run stops soon after it first diverges."""

    #: How long `check_opcode` runs the netlist after the prologue: the
    #: longest instruction (8 cycles), the next opcode fetch and the cycle
    #: after it, and a few more. A JAM never ends, so it runs until here.
    OPCODE_CYCLES = 18
    #: How many cycles to keep running after a divergence, to show the bus
    #: cycles after it in the report
    CONTEXT_CYCLES = 2
    #: How many bus cycles before a divergence the report shows, at most
    HISTORY_CYCLES = 16
    #: How long the CPU's /RES is held at the start of a run: as long as
    #: rustic6502 holds the netlist's at power-on
    RESET_CYCLES = 8
    #: Whether the chip has decimal mode, so that `check_program` has to stop
    #: at an opcode that uses it while D is set
    decimal_mode = True
    #: Where the code under test starts, after the prologue (and anything a
    #: subclass's `image` puts before it)
    code = CODE
    #: How many cycles everything before the code under test takes, so the
    #: code's first opcode is fetched in this cycle
    prologue_cycles = PROLOGUE_CYCLES

    def __init__(
        self,
        cpu: Mos6502Harness,
        probes: Sequence[Probe] = CPU_PROBES,
        pins: Mapping[str, str] = PINS,
        netlist: str | None = None,
        sync: Sequence[str] = ("sync",),
    ):
        """Compare `cpu` with `netlist` (a netlist file for rustic6502, or
        None for its built-in 6502), on `probes` as well as the pins. `pins`
        are the input pins a stimulus can drive, and their ports. SYNC on the
        netlist is the AND of the `sync` nodes."""
        self.cpu = cpu
        self.netlist = netlist
        self.sync = tuple(sync)
        self.probes = {probe.name: probe for probe in probes}
        if len(self.probes) != len(probes):
            raise ValueError("Two probes have the same name")
        dut = cpu.dut
        self._handles = {probe.name: _handle(dut, probe.path) for probe in probes}
        self._by_phase = {phase: [probe for probe in probes if phase in probe.phases + probe.write_phases] for phase in (1, 2)}
        self._pins = {name: _handle(dut, port) for name, port in pins.items()}
        #: Whether to keep comparing after the first divergence (NETLIST_SURVEY)
        self.survey = bool(os.getenv("NETLIST_SURVEY"))
        #: The probes to list phase by phase in reports (NETLIST_TRACE), and
        #: the cycle to start at (NETLIST_TRACE_FROM)
        self.trace = [name for name in os.getenv("NETLIST_TRACE", "").split(",") if name]
        self.trace_from = int(os.getenv("NETLIST_TRACE_FROM", "-1"))
        if unknown := [name for name in self.trace if name not in self.probes]:
            raise ValueError(f"NETLIST_TRACE names probes that don't exist: {', '.join(unknown)}")
        self._traced: list[tuple[int, int, list[tuple[int | None, int]]]] = []
        #: The run in progress: the netlist's trace, the first cycle whose
        #: probes are compared, and the cycle running now
        self._expected: Sequence[CycleSample] = ()
        self._compare_from = 0
        self._cycle = -1
        self._divergence: Divergence | None = None
        self._surveyed: dict[str, _Survey] = {}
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

    def image(self, rng: random.Random, p: int, code: Iterable[int], nops: bool = False) -> tuple[bytes, Setup]:
        """The memory image the checks run: `code` at `self.code`, after the
        prologue, in memory full of random bytes (see `random_image`) or of
        NOPs (see `nop_image`). A chip with more state than the CPU's
        overrides this to set it up before the prologue."""
        return (nop_image if nops else random_image)(rng, p, code)

    def run_netlist(
        self,
        memory: bytes,
        cycles: int,
        stimulus: Sequence[PinChange] = (),
        probes: Sequence[Probe] | None = None,
    ) -> list[CycleSample]:
        """Run `memory` on the netlist, tracing what this comparison compares,
        or only `probes` of it (see `run_netlist`)."""
        traced = list(self.probes.values()) if probes is None else probes
        return run_netlist(memory, cycles, self.netlist, stimulus, traced, self.sync)

    # region Running

    def _after_reset(self, expected: Sequence[CycleSample]):
        """Called once `run_cpu` has reset the CPU into a run's memory, just
        before the first cycle, with the netlist's trace of the run. A chip
        with state that neither reset nor a program can set copies the
        netlist's into the HDL here."""

    def _phase_end(self, phase: int):
        cycle = self._cycle
        if self.trace and 0 <= cycle < len(self._expected):
            expected = self._expected[cycle].phase(phase)
            self._traced.append((cycle, phase, [(self._value(name), expected[name]) for name in self.trace]))
        if self._compare_from <= cycle < len(self._expected) and (self._divergence is None or self.survey):
            self._compare_phase(cycle, phase)
        if self._half_cycle is not None:
            self._half_cycle += 1
            self._drive(self._half_cycle + 1)

    def _drive(self, half_cycle: int):
        """Make the changes that take effect from the start of `half_cycle`."""
        for change in self._stimulus:
            if change.half_cycle == half_cycle:
                self._pins[change.pin].value = change.level

    def _compare_phase(self, cycle: int, phase: int):
        expected = self._expected[cycle].phase(phase)
        retired = cycle > self._compare_from and self._expected[cycle - 1].bus.sync
        differences: list[tuple[str, int | None, int | None]] = []
        write = not self._expected[cycle].bus.read and cycle > 0 and self._expected[cycle - 1].bus.read
        for probe in self._by_phase[phase]:
            if probe.retired and not retired:
                continue
            if phase not in probe.phases and not write:
                continue
            ours = self._value(probe.name)
            if ours is not None:
                ours &= probe.mask
            theirs = expected[probe.name]
            if ours != theirs:
                differences.append((probe.name, ours, theirs))
        self._record(cycle, phase, differences)

    def _value(self, name: str) -> int | None:
        """The HDL's value of the probe `name`, or None if it isn't 0s and
        1s. A chip whose pins the harness models overrides this for them."""
        return _read(self._handles[name])

    def _record(self, cycle: int, phase: int, differences: list[tuple[str, int | None, int | None]]):
        if not differences:
            return
        if self._divergence is None:
            self._divergence = Divergence(cycle, phase, differences)
        elif (self._divergence.cycle, self._divergence.phase) == (cycle, phase):
            # The bus cycle is compared after the probes at the end of Phi2,
            # but reported first
            self._divergence.differences[:0] = differences
        for name, ours, theirs in differences:
            if name in self._surveyed:
                self._surveyed[name].count += 1
            else:
                self._surveyed[name] = _Survey(cycle, phase, ours, theirs)

    async def run_cpu(
        self,
        memory: bytes,
        cycles: int,
        stimulus: Sequence[PinChange] = (),
        expected: Sequence[CycleSample] = (),
        compare_from: int = 0,
        probes: Sequence[Probe] | None = None,
    ) -> tuple[list[BusCycle], Divergence | None]:
        """Reset the CPU into `memory` and run it for `cycles` cycles, from the
        first opcode fetch, while `stimulus` drives its input pins. Each cycle
        is compared with the netlist's in `expected`: its bus cycle, and from
        cycle `compare_from` on, the probes (or only `probes` of them, which
        the netlist's run has to have traced). The run stops a few cycles
        after the first divergence (unless surveying).

        Returns the bus cycles, and the first divergence, if any."""
        compared = list(self.probes.values()) if probes is None else probes
        self._by_phase = {phase: [probe for probe in compared if phase in probe.phases + probe.write_phases] for phase in (1, 2)}
        cpu = self.cpu
        # The last run's stimulus can have left a pin asserted
        cpu.release_pins()
        cpu.memory = bytearray(memory)
        await cpu.reset(self.RESET_CYCLES)
        # Depending on what it was doing, the CPU can write to memory in the
        # cycles after /RES goes low. The netlist starts from power-on, so
        # restore the image to start both from the same memory.
        cpu.memory = bytearray(memory)
        self._after_reset(expected)
        self._expected = expected
        self._compare_from = compare_from
        self._divergence = None
        self._surveyed = {}
        self._traced = []
        self._stimulus = stimulus
        self._half_cycle = -1
        for change in stimulus:
            if change.half_cycle <= 0:
                self._pins[change.pin].value = change.level
        trace: list[BusCycle] = []
        try:
            for cycle in range(cycles):
                divergence = self._divergence
                if divergence is not None and not self.survey and cycle > divergence.cycle + self.CONTEXT_CYCLES:
                    break
                self._cycle = cycle
                bus = await cpu.cycle()
                trace.append(bus)
                if cycle < len(expected) and bus != expected[cycle].bus:
                    self._record(cycle, 2, [("bus cycle", None, None)])
        finally:
            self._cycle = -1
            self._expected = ()
            self._half_cycle = None
            self._stimulus = ()
        return trace, self._divergence

    async def compare(
        self,
        memory: bytes,
        netlist: list[CycleSample],
        until: int,
        setup: str,
        stimulus: Sequence[PinChange] = (),
        code: int | None = None,
        probes: Sequence[Probe] | None = None,
    ) -> str | None:
        """Run `memory` on the CPU, with the same stimulus as the netlist's
        run of it, and compare the two over cycles [0, until): the pins from
        the first cycle, and the probes (or only `probes` of them) from the
        first fetch from `code` (by default `self.code`), once the program has
        set up the state they depend on. Returns a report of the first
        divergence, or None."""
        start = _code_fetch(memory, netlist, self.code if code is None else code)
        trace, divergence = await self.run_cpu(memory, until, stimulus, netlist[:until], start, probes)
        if divergence is None:
            return None
        return self.describe(divergence, trace, netlist, start, setup)

    # endregion

    # region Reports

    def _label(self, name: str) -> str:
        return self.probes[name].label if name in self.probes else name

    def _format(self, name: str, value: int | None) -> str:
        if name in self.probes:
            return self.probes[name].format(value)
        return "X" if value is None else str(value)

    def describe(
        self, divergence: Divergence, cpu: list[BusCycle], netlist: list[CycleSample], compare_from: int, setup: str
    ) -> str:
        """A report of a divergence: where it happened, what differs, and the
        bus cycles around it."""
        cycle = divergence.cycle
        lines = [f"Diverged at {where(netlist, cycle, divergence.phase)} ({setup}):"]
        for name, ours, theirs in divergence.differences:
            if name == "bus cycle":
                lines.append(f"  bus cycle: {cpu[cycle]}, netlist {netlist[cycle].bus}")
            else:
                lines.append(f"  {self._label(name)}: {self._format(name, ours)}, netlist {self._format(name, theirs)}")
        lines.append("Bus cycles:")
        first = max(0, min(compare_from, cycle) - 1, cycle - self.HISTORY_CYCLES)
        for i in range(first, min(len(cpu), cycle + self.CONTEXT_CYCLES + 1)):
            marker = "!!" if i == cycle else "  "
            lines.append(f"  {marker} {i:3}: {cpu[i]!s:<16} netlist {netlist[i].bus}")
        if self.trace:
            start = self.trace_from if self.trace_from >= 0 else cycle - 16
            lines.append(f"Traced signals, {' / '.join(self.trace)} (ours, netlist):")
            for traced_cycle, phase, values in self._traced:
                if start <= traced_cycle <= cycle + self.CONTEXT_CYCLES:
                    shown = "  ".join(
                        f"{self._format(name, ours & self.probes[name].mask if ours is not None else None)}"
                        f" {self._format(name, theirs)}"
                        for name, (ours, theirs) in zip(self.trace, values)
                    )
                    marker = "!!" if any((o & self.probes[n].mask if o is not None else None) != t
                                         for n, (o, t) in zip(self.trace, values)) else "  "
                    lines.append(f"  {marker} {traced_cycle:5} Phi{phase}: {shown}")
        if self.survey:
            lines.append("Every signal that diverged (first divergence, and how many phases):")
            for name, seen in sorted(self._surveyed.items(), key=lambda item: (item[1].cycle, item[1].phase)):
                values = "" if name == "bus cycle" else (
                    f": {self._format(name, seen.ours)}, netlist {self._format(name, seen.theirs)}"
                )
                lines.append(
                    f"  {self._label(name)} at {where(netlist, seen.cycle, seen.phase)}{values}, {seen.count} phases"
                )
        return "\n".join(lines)

    # endregion

    # region Programs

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
        memory, setup = self.image(rng, p, [opcode, *operands])

        netlist = self.run_netlist(memory, self.prologue_cycles + self.OPCODE_CYCLES)
        code = _code_fetch(memory, netlist, self.code)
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
        LXA, or (on a chip with decimal mode) one in `DECIMAL_OPCODES` while D
        is set (the program can set D with SED, PLP or RTI).
        """
        rng = random.Random(seed)
        memory, setup = self.image(rng, rng.randrange(0x100) & ~D_FLAG, [])
        netlist = self.run_netlist(memory, cycles)
        code = _code_fetch(memory, netlist, self.code)
        until = len(netlist)
        for i in range(code, len(netlist) - 1):
            bus = netlist[i].bus
            if not bus.sync:
                continue
            decimal = self.decimal_mode and any(netlist[j].phi2["p"] & D_FLAG for j in (i, i + 1))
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
        memory, setup = self.image(rng, p, [opcode, *operands], nops=True)
        fetch = 2 * self.prologue_cycles
        stimulus = [PinChange(c.half_cycle + fetch, c.pin, c.level) for c in changes]
        netlist = self.run_netlist(memory, self.prologue_cycles + cycles, stimulus)
        if _code_fetch(memory, netlist, self.code) != self.prologue_cycles:
            raise NetlistError(f"The prologue didn't take {self.prologue_cycles} cycles on the netlist")
        events = ", ".join(f"{c.pin}={c.level} at {c.half_cycle:+d}" for c in changes)
        return await self.compare(
            memory,
            netlist,
            len(netlist),
            f"seed {seed}, {setup}, operands [{' '.join(f'{b:02X}' for b in operands)}], {events}",
            stimulus,
        )

    # endregion


def where(netlist: Sequence[CycleSample], cycle: int, phase: int) -> str:
    """Where a cycle is in the program, for reports: the instruction running,
    and how far into it."""
    fetches = [i for i in range(cycle + 1) if netlist[i].bus.sync]
    text = f"cycle {cycle}, Phi{phase}"
    if fetches:
        fetch = netlist[fetches[-1]].bus
        step = cycle - fetches[-1]
        text += f", T+{step} of {fetch.data:02X} {MNEMONICS[fetch.data]} fetched from {fetch.address:04X}"
        # The previous instruction finishes during the first two cycles of the
        # next one
        if step <= 1 and len(fetches) > 1:
            previous = netlist[fetches[-2]].bus.data
            text += f", after {previous:02X} {MNEMONICS[previous]}"
    return text


def _code_fetch(memory: bytes, netlist: list[CycleSample], code: int = CODE) -> int:
    """The cycle that fetches the first opcode from `code`, after the
    prologue. Checks that the netlist's trace starts at the first opcode
    fetch, as the CPU's does."""
    fetch = next((i for i, c in enumerate(netlist) if c.bus.sync and c.bus.address == code), None)
    if netlist[0].bus != BusCycle(ORIGIN, True, memory[ORIGIN], True) or fetch is None:
        raise NetlistError(
            f"rustic6502's trace doesn't start at the first opcode fetch, from {ORIGIN:04X}, "
            f"or never fetches from {code:04X}:\n"
            + "\n".join(f"  {i:3}: {c.bus}" for i, c in enumerate(netlist[:16]))
        )
    return fetch


# endregion
