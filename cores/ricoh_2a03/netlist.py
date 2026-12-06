"""Compare the 2A03 with the transistor-level netlist of a real one.

This is the 6502's netlist comparison (`cores/mos_6502/netlist.py`), run on
the Visual 2A03 netlist, which rustic6502 simulates like the Visual6502 one.
It compares the CPU core the same way, under its `cpu` instance, and the rest
of the chip as well:

- `CHIP_PROBES`: the APU clocks, the register strobes, the frame counter's
  outputs, both DMA controllers' control lines, RDY, the internal data bus
  and the pins, at the end of both phases.
- `APU_PROBES`: every channel's registers, counters, LFSRs and flags, and the
  channel outputs, at the end of both phases.
- The clock pins (`check_clock`): `CLK`, Phi1, Phi2 and `M2` every `CLK`
  half-cycle, on a run of the netlist with a row per `CLK` toggle, since `M2`
  changes in the middle of Phi1.

The netlist names the APU's nodes after what they hold (`sq0_p` is square
0's period register), and each probe pairs one with the VHDL signal that
models the same latch. The real chip's counters keep two nodes per bit: the
value, which `xx_t0` and the like name, and the next value worked out during
ACLK1, which is `xx_+t0`. The value is the one compared, and it's
`apu_counter.value`.

**Starting state.** rustic6502 starts the netlist from power-on every run,
and resets it into the program. The VHDL runs every test one after the
other, so it carries on from where the last one left off. `/RES` clears the
APU's counters and flags on both, but not the registers a program writes,
like the periods, the DMC's address or `$4017`. So every program starts with
`init_block`, which writes every register, before the prologue sets up the
CPU's registers. Before each run, `POWER_ON_PROGRAM` writes all of them on the
VHDL with the values the netlist powers on with. A few latches can't be set by
a program: the sprite DMA's page, the DMC's sample buffer, the noise
channel's random LFSR, and the noise channel's and the DMC's frequency LFSRs.
Those are forced to the netlist's values (`POWER_ON`) until the strobe that
next loads them.

**What isn't compared.** A few things the netlist does look like flaws in it,
or in how rustic6502 simulates it, rather than what a real 2A03 does. The
programs avoid them, and the comparison stops before them:

- A read of `$4017` (see `READABLE`).
- Noise period index `$C` (see `UNCOMPARED_NOISE_PERIOD`).
- A DMC fetch right after a sprite DMA write (see
  `Ricoh2A03Comparison.comparable`).
- The data bus in Phi1 of a write that follows another write. The CPU's pad
  drivers hold the last byte into Phi1, racing the next byte into the data
  output register, and the netlist mixes the two as the event order falls
  (see `CORE_PROBES`). A write after a read is compared in Phi1: the pins
  put out the bus's last byte until the CPU drives it in Phi2.

**Floating pins.** During reset the 2A03 floats its address, R/W, `OUT` and
`/IN` pins, and its CPU keeps running, on whatever the board's traces hold.
The harness models those (see `Ricoh2A03Harness`), and the pins' probes
(`BOARD_PINS`) compare the board's view of them, rather than the ports, which
keep their values. rustic6502 changes an input pin once the clock edge that
starts its half-cycle has settled, so a pin the edge changes is driven
before /RES floats it. The 6502's comparison drives a change from the start
of its half-cycle, which lets the VHDL's /RES act before the edge has driven
the pins, so this one waits for each half-cycle to settle.

The 2A03 has no RDY or SYNC pin, so its CPU's RDY is a probe, and the bus
cycles' SYNC is the CPU's while it owns the address pins. Its decimal mode is
cut, so `check_program` compares ADC and SBC with D set like any other
opcode.

The netlist is the Visual 2A03 one built into rustic6502 (`2a03`).
"""

import random
import subprocess
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cocotb.handle import Force, Release

from cores.mos_6502 import netlist as mos_6502_netlist
from cores.mos_6502.harness import RESET_VECTOR, BusCycle
from cores.mos_6502.netlist import (
    CPU_PROBES,
    CycleSample,
    Divergence,
    NetlistComparison,
    NetlistError,
    PinChange,
    Probe,
    Setup,
    _handle,
    line,
    nop_image,
    random_image,
    vector,
)
from cores.ricoh_2a03.harness import HALVES_PER_PHASE, Ricoh2A03Harness

if TYPE_CHECKING:
    from ricoh_2a03 import Ricoh2a03 as DUT

#: The Visual 2A03 netlist's name among rustic6502's built-in netlists
NETLIST = "2a03"


def available() -> bool:
    """Whether rustic6502 is on the PATH, and has the netlist built in."""
    if not mos_6502_netlist.available():
        return False
    result = subprocess.run(["rustic6502", "netlists"], check=False, capture_output=True, text=True)
    names = [line.split()[0] for line in result.stdout.splitlines() if line.strip()]
    return result.returncode == 0 and NETLIST in names


# region Signals


def reversed_vector(prefix: str, width: int, path: str, phases: tuple[int, ...] = (1, 2)) -> Probe:
    """A probe of the nodes `<prefix>0` to `<prefix><width - 1>`, whose bit 0
    is the HDL signal's top bit. The netlist numbers some LFSRs from the other
    end."""
    return Probe(prefix, path, tuple(f"{prefix}{width - 1 - i}" for i in range(width)), phases=phases)


#: The register strobes. The netlist's write strobes are high during Phi2 of
#: the write, like the VHDL's; its read strobes are active-low.
_WRITES = ["4000", "4001", "4002", "4003", "4004", "4005", "4006", "4007", "4008", "400A", "400B", "400C",
           "400E", "400F", "4010", "4011", "4012", "4013", "4014", "4015", "4016", "4017", "401A"]  # fmt: skip
_READS = ["4015", "4016", "4017", "4018", "4019", "401A"]

#: What connects the APU, the DMA controllers and the CPU
CHIP_PROBES: list[Probe] = [
    line("apu_clk1", "ACLK1"),
    line("apu_/clk2", "ACLK2", active_low=True),
    line("rdy", "RDY"),
    *(line(f"w{address.lower()}", f"W{address}") for address in _WRITES),
    *(line(f"/r{address.lower()}", f"R{address}", active_low=True) for address in _READS),
    line("irq_internal", "INT"),
    line("snd_halt", "LOCK"),
    line("frm_/quarter", "LFO1", active_low=True),
    line("frm_/half", "LFO2", active_low=True),
    line("/ab_use_pcm", "DMCAB", active_low=True),
    # Unnamed: it pauses the sprite DMA while the DMC fetches
    line("11515", "RUNDMC"),
    # High while the DMC is ready, despite its name: it's low while the DMC's
    # DMA is active, and lets the CPU's RDY high
    line("pcm_dma_/rdy", "DMCRDY"),
    line("pcm_irq_out", "DMCINT"),
    line("ab_use_spr_r", "SPR_CPU"),
    line("ab_use_spr_w", "SPR_PPU"),
    # rustic6502 puts memory on the data pins during Phi1 already, while the
    # harness waits for Phi2, as the real bus does, so a read's Phi1 isn't
    # compared. A write's is, after a read: the pins drive the bus from the
    # start of the cycle, and the CPU only drives it in Phi2, so they put out
    # the byte the bus last held. After another write, the CPU's pad drivers
    # (enabled by RnWstretched, which holds the last byte into Phi1) race the
    # data output register loading the next byte at the Phi1 edge, and the
    # netlist's bus mixes the two bytes' bits as the event order falls (the
    # same under both of rustic6502's process models). That's not compared.
    replace(vector("_db", 8, "bus_DB", phases=(2,)), write_phases=(1,)),
    vector("out", 3, "out_pins_OUT"),
    line("joy1", "in0_pin_n_IN0"),
    line("joy2", "in1_pin_n_IN1"),
]


def _envelope(prefix: str, path: str) -> list[Probe]:
    return [
        line(f"{prefix}envmode", f"{path}.constant_volume"),
        line(f"{prefix}lenhalt", f"{path}.loop_envelope"),
        vector(f"{prefix}envp", 4, f"{path}.volume_register"),
        vector(f"{prefix}envt", 4, f"{path}.decay_counter.value"),
        vector(f"{prefix}envc", 4, f"{path}.envelope_counter.value"),
    ]


def _length(prefix: str, path: str, silenced: str, carry: Probe) -> list[Probe]:
    """A channel's length counter. Its `xx_len_reload` steps the counter, and
    the carry into it (`xx_LC`) is the inverse of the halt flag."""
    return [
        line(f"{prefix}en", f"{path}.enabled"),
        line(f"{prefix}on", f"{path}.counting"),
        line(f"{prefix}silence", silenced),
        line(f"{prefix}len_reload", f"{path}.step"),
        vector(f"{prefix}len", 8, f"{path}.counter.value"),
        carry,
    ]


def _square(channel: int) -> list[Probe]:
    prefix, path = f"sq{channel}_", f"square{channel}"
    output = "AB"[channel]
    return [
        vector(f"{prefix}duty", 2, f"{path}.duty_register"),
        line(f"{prefix}swpen", f"{path}.sweep_enabled"),
        vector(f"{prefix}swpp", 3, f"{path}.sweep_period"),
        line(f"{prefix}swpdir", f"{path}.DEC"),
        vector(f"{prefix}swpb", 3, f"{path}.SR"),
        vector(f"{prefix}p", 11, f"{path}.period_register"),
        vector(f"{prefix}t", 11, f"{path}.frequency_counter.value"),
        vector(f"{prefix}c", 3, f"{path}.duty_counter.value"),
        vector(f"{prefix}swpt", 3, f"{path}.sweep_counter.value"),
        *_envelope(prefix, f"{path}.envelope"),
        *_length(prefix, f"{path}_length", f"NOSQ{output}", line(f"{prefix}/lenhalt", f"SQ{output}_LC")),
        vector(f"{prefix}out", 4, f"SQ{output}"),
    ]


#: Every channel's registers, counters and flags, and its output
APU_PROBES: list[Probe] = [
    *_square(0),
    *_square(1),
    line("tri_lin_en", "triangle.control"),
    vector("tri_lin", 7, "triangle.linear_register"),
    vector("tri_p", 11, "triangle.period_register"),
    vector("tri_lc", 7, "triangle.linear_counter.value"),
    vector("tri_t", 11, "triangle.frequency_counter.value"),
    vector("tri_c", 5, "triangle.output_counter.value"),
    *_length("tri_", "triangle_length", "NOTRI", line("tri_/lin_en", "TRI_LC")),
    vector("tri_out", 4, "TRI"),
    line("noi_lfsrmode", "noise.mode"),
    vector("noi_freq", 4, "noise.period_index"),
    reversed_vector("noi_t", 11, "noise.frequency_lfsr"),
    # The static registers, which shift as the frequency LFSR reloads
    reversed_vector("noi_c", 15, "noise.random_registers"),
    *_envelope("noi_", "noise.envelope"),
    *_length("noi_", "noise_length", "NORND", line("noi_/lenhalt", "RND_LC")),
    vector("noi_out", 4, "RND"),
    line("pcm_irqen", "delta_modulation.irq_enabled"),
    line("pcm_loop", "delta_modulation.loop_sample"),
    vector("pcm_freq", 4, "delta_modulation.rate_index"),
    vector("pcm_sa", 8, "delta_modulation.address_register"),
    vector("pcm_l", 8, "delta_modulation.length_register"),
    line("pcm_irq", "delta_modulation.interrupt_flag"),
    line("pcm_en", "delta_modulation.enabled"),
    vector("pcm_a", 15, "delta_modulation.address_count"),
    vector("pcm_lc", 12, "delta_modulation.length_counter.value"),
    vector("pcm_bits", 3, "delta_modulation.bit_counter.value"),
    reversed_vector("pcm_t", 9, "delta_modulation.frequency_lfsr"),
    vector("pcm_buf", 8, "delta_modulation.sample_buffer"),
    vector("pcm_sr", 8, "delta_modulation.shift_register"),
    vector("pcm_out", 7, "DMC"),
    line("frm_seqmode", "frame.mode_register"),
    line("frm_intmode", "frame.inhibit_register"),
    line("frame_irq", "frame.interrupt_flag"),
    vector("frm_t", 15, "frame.lfsr"),
    vector("spr_page", 8, "spr_dma.page"),
    Probe("spr_addr", "spr_dma.low_address", tuple(f"spr_addr{i}" for i in range(8))),
    line("spr_startdma", "spr_dma.start_pending"),
    # Unnamed: the latches behind `spr_data`, which only drives the bus
    Probe("dma_buffer", "dma_buf.buffer_latch", tuple(str(node) for node in range(13212, 13204, -1))),
]

#: The latches no program can set, which get the netlist's power-on values
#: before each run, and the strobe that next loads each one. The noise
#: channel's random LFSR has two: the static registers, which step when the
#: frequency LFSR reloads (`NFLOAD`), and the latch copied from them during
#: ACLK1. The noise channel's and the DMC's frequency LFSRs run all the time,
#: and only reload their seed once they reach their last state, so when they
#: do depends on where they were at power-on. /RES only shifts zeros into
#: them for as long as it's held, which isn't long enough to clear them. Their
#: output latches copy the next state from the forced one during ACLK1.
POWER_ON: list[tuple[Probe, str]] = [
    (vector("spr_page", 8, "spr_dma.page"), "W4014"),
    (vector("pcm_buf", 8, "delta_modulation.sample_buffer"), "delta_modulation.PCM"),
    (reversed_vector("noi_c", 15, "noise.random_registers"), "noise.NFLOAD"),
    (reversed_vector("noi_c", 15, "noise.random_lfsr"), "ACLK1"),
    (reversed_vector("noi_t", 11, "noise.frequency_lfsr"), "ACLK1"),
    (reversed_vector("pcm_t", 9, "delta_modulation.frequency_lfsr"), "ACLK1"),
]

#: The CPU core, and what connects it to the rest of the chip: what the
#: opcode, program and stimulus checks compare, which leave the APU quiet
CORE_PROBES: list[Probe] = [probe.under("cpu") for probe in CPU_PROBES] + CHIP_PROBES

#: What the frame counter's quarter and half frames step, after a channel's
#: prefix: the length counters (and whether they've finished), the
#: envelopes and the sweep counters
_FRAME_STEPPED = ("len", "on", "silence", "envt", "envc", "swpt")

#: What the frame counter checks compare: the chip probes (the frame
#: counter's outputs and interrupt among them), the frame counter, and what
#: it steps. They run for a whole frame or more, and every probe makes each
#: cycle slower to compare, so they leave out the CPU core's, which the pins
#: show the effects of, and the channels' timers.
FRAME_PROBES: list[Probe] = CHIP_PROBES + [
    probe
    for probe in APU_PROBES
    if probe.name.startswith(("frm_", "frame_"))
    or probe.name.split("_", 1)[1] in _FRAME_STEPPED
    or probe.name == "tri_lc"
]

#: Everything compared
PROBES: list[Probe] = CORE_PROBES + APU_PROBES

#: The address multiplexer's DMC and sprite DMA write selects, traced on every
#: run to find where `Ricoh2A03Comparison.comparable` stops comparing
MULTIPLEXER_TRACE: list[Probe] = [
    replace(line("ab_use_pcm", "DMCAB"), name="multiplexer:ab_use_pcm"),
    replace(line("ab_use_spr_w", "SPR_PPU"), name="multiplexer:ab_use_spr_w"),
]

#: The probes of pins the 2A03 floats during reset, and the field of the
#: harness's `BoardPins` that holds each as the board sees it
BOARD_PINS = {"out": "out", "joy1": "in0", "joy2": "in1"}

#: The input pins a stimulus can drive. The 2A03 has no RDY pin.
PINS: dict[str, str] = {
    "res": "reset_pin_n_RES",
    "irq": "irq_pin_n_IRQ",
    "nmi": "nmi_pin_n_NMI",
}

#: The netlist's SYNC is the CPU's, while it owns the address pins, like the
#: VHDL's `sync_SYNC`
SYNC = ("c_sync", "ab_use_cpu")

# endregion

# region Programs

#: The registers `init_block` writes, in order: the enables first, so the
#: length writes load the counters, then the frame counter, the channels, and
#: the OUT pins. `$4014` would start a sprite DMA, so it isn't written.
REGISTERS = [0x4015, 0x4017, *range(0x4000, 0x4009), *range(0x400A, 0x400D), *range(0x400E, 0x4014), 0x4016]

#: What `init_block` writes by default: every channel off, the frame
#: interrupt inhibited, and the 4-step sequence, so nothing the APU does can
#: reach the CPU
QUIET = {address: 0 for address in REGISTERS} | {0x4017: 0x40}

#: How many cycles each register write in `init_block` takes
WRITE_CYCLES = 6


def init_block(registers: Mapping[int, int]) -> list[int]:
    """Write each register, in order: `LDA #value`, `STA address`."""
    code: list[int] = []
    for address, value in registers.items():
        code += [0xA9, value, 0x8D, address & 0xFF, address >> 8]
    return code


#: The noise period the programs don't use. The netlist's PLA gives it a seed
#: of $242 (in `noise.frequency_lfsr`'s bit order), which reloads every 482
#: APU cycles, rather than $642, which reloads every 381: the period NESdev
#: documents (762 CPU cycles), and the VHDL's. The pull-down from seed bit 10
#: (node 11534) gated by this period's decoder line (node 11646) looks like a
#: flaw in the netlist, so it isn't compared.
UNCOMPARED_NOISE_PERIOD = 0xC


def register_value(rng: random.Random, address: int) -> int:
    """A random value to write to a register."""
    value = rng.randrange(0x100)
    if address == 0x400E and value & 0x0F == UNCOMPARED_NOISE_PERIOD:
        value ^= 0x01
    return value


def random_registers(rng: random.Random, dmc: bool = True) -> dict[int, int]:
    """A random value for every register `init_block` writes. Without `dmc`,
    the DMC stays off, so no DMA can stall the CPU during the block."""
    registers = {address: register_value(rng, address) for address in REGISTERS}
    if not dmc:
        registers[0x4015] &= ~0x10
    return registers


def delay(rng: random.Random) -> list[int]:
    """`LDX #n`, `DEX`, `BNE` back to it: 2 + 5n - 1 cycles, for a random n."""
    return [0xA2, rng.randrange(1, 40), 0xCA, 0xD0, 0xFD]


#: The registers a program can read. Not `$4017`: the netlist's `$4015` read
#: strobe (`/r4015`) doesn't decode A1, so on the netlist a read of `$4017`
#: is a read of `$4015` too, which returns the APU's status instead of the
#: controller port, and acknowledges the frame interrupt. A real 2A03 doesn't
#: do that (games read the second controller from `$4017`), so it's taken to
#: be a flaw in the netlist, and isn't compared.
READABLE = [address for address in range(0x4000, 0x4020) if address != 0x4017]


def register_access(rng: random.Random) -> list[int]:
    """A random read or write of `$4000`-`$401F`: mostly writes of the
    registers a program sets, and now and then `$4014`, which starts a sprite
    DMA."""
    kind = rng.randrange(32)
    if kind == 0:
        address = 0x4014
    elif kind < 20:
        address = rng.choice(REGISTERS)
    elif kind < 24:
        address = 0x4000 + rng.randrange(0x20)
    elif kind < 28:
        return [0xAD, 0x15, 0x40]  # LDA $4015
    else:
        address = rng.choice(READABLE)
        return [0xAD, address & 0xFF, address >> 8]  # LDA address
    return [0xA9, register_value(rng, address), 0x8D, address & 0xFF, address >> 8]  # LDA #value, STA address


def jump_here(address: int) -> list[int]:
    return [0x4C, address & 0xFF, address >> 8]


#: Where `POWER_ON_PROGRAM` runs from
POWER_ON_ORIGIN = 0x8000

#: Sets the registers to what the netlist powers on with, all zeros: run on
#: the VHDL before each comparison, which then resets it. The write of `$80`
#: to `$4017` makes a quarter and a half frame straight away, which clears the
#: reload flags that writing the other registers set.
POWER_ON_PROGRAM = (
    init_block({address: 0 for address in REGISTERS if address != 0x4017} | {0x4017: 0x80})
    + init_block({0x4017: 0x00})
    + jump_here(POWER_ON_ORIGIN + 5 * (len(REGISTERS) + 1))
)


#: An IRQ handler that acknowledges both of the APU's interrupts: reading
#: `$4015` clears the frame interrupt, and writing `$4010` with bit 7 clear
#: clears the DMC's (and turns it off)
IRQ_HANDLER = [
    0x48,               # PHA
    0xAD, 0x15, 0x40,   # LDA $4015
    0xA9, 0x0F,         # LDA #$0F
    0x8D, 0x10, 0x40,   # STA $4010
    0x68,               # PLA
    0x40,               # RTI
]  # fmt: skip

# endregion

# region Clock pins

#: The nodes `run_clock_netlist` traces: `CLK`, the CPU core's Phi1 and Phi2
#: outputs (which the rest of the chip runs on), the `M2` pad (which the
#: netlist names `phi2`), and the gates of its driver's pull-up and pull-down,
#: which are both low while it floats
CLOCK_NODES = ["clk_in", "clk1out", "clk2out", "phi2", "10803", "10811"]


@dataclass(frozen=True)
class ClockSample:
    """The clock pins at the end of a `CLK` half-cycle."""

    clk: int
    phi1: int
    phi2: int
    #: The `M2` pin as the board sees it: while it floats, its last level
    m2: int
    m2_driven: int

    def __str__(self) -> str:
        return f"CLK {self.clk} Phi1 {self.phi1} Phi2 {self.phi2} M2 {self.m2}{'' if self.m2_driven else ' (floating)'}"


def run_clock_netlist(half_cycles: int, stimulus: Sequence[PinChange] = ()) -> list[ClockSample]:
    """Run the netlist for `half_cycles` half-cycles of `CLK`, one per row of
    the trace (rustic6502's `--clock-ratio 1`), while `stimulus` drives its
    pins, and sample the clock pins after each. The stimulus counts in `CLK`
    half-cycles too, and memory is all zeros: the CPU runs BRKs."""
    with tempfile.TemporaryDirectory() as tmp:
        trace = Path(tmp) / "trace.txt"
        command = [
            "rustic6502", "run", "--netlist", NETLIST, "--clock-ratio", "1",
            "--cycles", str(half_cycles // 2 + 1), "--trace-node", ",".join(CLOCK_NODES),
            "--trace-format", "table", "--trace-out", str(trace),
        ]  # fmt: skip
        if stimulus:
            vcd = Path(tmp) / "stimulus.vcd"
            vcd.write_text(mos_6502_netlist.stimulus_vcd(stimulus))
            command += ["--stimulus", str(vcd)]
        result = subprocess.run(command, check=False, capture_output=True, text=True)
        if result.returncode != 0:
            raise NetlistError(f"rustic6502 failed:\n{result.stderr}")
        lines = trace.read_text().splitlines()
    names = lines[0].lstrip("# ").split()[1:]
    columns = [names.index(node if not node.isdigit() else f"n{node}") for node in CLOCK_NODES]
    samples = []
    m2 = 0
    for row in lines[1 : half_cycles + 1]:
        values = row.split()[1:]
        clk, clk1out, clk2out, pad, pull_up, pull_down = (int(values[i]) for i in columns)
        driven = pull_up | pull_down
        m2 = pad if driven else m2
        samples.append(ClockSample(clk, clk1out, clk2out, m2, driven))
    return samples


# endregion


class Ricoh2A03Comparison(NetlistComparison):
    """Runs programs on the 2A03 and on its netlist, and compares them.

    Every program starts with `init_block`, so `code` and `prologue_cycles`
    count it in."""

    decimal_mode = False
    code = mos_6502_netlist.CODE + len(init_block(QUIET))
    prologue_cycles = mos_6502_netlist.PROLOGUE_CYCLES + WRITE_CYCLES * len(QUIET)

    def __init__(self, cpu: Ricoh2A03Harness, probes: Sequence[Probe] = PROBES):
        """Compare `cpu` with the netlist on `probes` (by default, everything)
        as well as the pins."""
        super().__init__(cpu, probes, PINS, NETLIST, SYNC)
        dut = cpu.dut
        self._power_on = [
            (_power_on_name(probe), _handle(dut, probe.path), _handle(dut, strobe), probe.path)
            for probe, strobe in POWER_ON
        ]
        #: The power-on values still forced, until their strobes load them:
        #: each one's signal, strobe and path
        self._forced: list[tuple[Any, Any, str]] = []
        #: The probes of the signals being released at the end of this phase,
        #: which still read their forced values, so aren't compared until the
        #: next
        self._releasing: set[str] = set()
        self._harness = cpu
        #: The half-cycle whose pin changes are waiting for it to settle
        self._settling: int | None = None
        cpu.on_phase_settled = self._settled

    @classmethod
    async def start(  # type: ignore[override]
        cls, dut: "DUT", probes: Sequence[Probe] = PROBES
    ) -> "Ricoh2A03Comparison":
        cpu = Ricoh2A03Harness(dut)
        await cpu.start()
        return cls(cpu, probes)

    def image(
        self, rng: random.Random, p: int, code: Iterable[int], nops: bool = False, registers: Mapping[int, int] = QUIET
    ) -> tuple[bytes, Setup]:
        """Like the 6502's, with `init_block(registers)` before the prologue.
        `registers` has to write the same registers as `QUIET`, so that the
        code starts at `self.code`."""
        if list(registers) != list(QUIET):
            raise ValueError("The init block has to write every register in REGISTERS, in order")
        return (nop_image if nops else random_image)(rng, p, code, init_block(registers))

    def run_netlist(
        self,
        memory: bytes,
        cycles: int,
        stimulus: Sequence[PinChange] = (),
        probes: Sequence[Probe] | None = None,
    ) -> list[CycleSample]:
        traced = list(self.probes.values()) if probes is None else list(probes)
        traced += POWER_ON_TRACE + MULTIPLEXER_TRACE
        return mos_6502_netlist.run_netlist(memory, cycles, self.netlist, stimulus, traced, self.sync)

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
        """Like the 6502's, but over cycles [0, `comparable(netlist, until)`)."""
        return await super().compare(memory, netlist, self.comparable(netlist, until), setup, stimulus, code, probes)

    @staticmethod
    def comparable(netlist: Sequence[CycleSample], until: int) -> int:
        """Where to stop comparing a run of the netlist that would otherwise
        stop at `until`: before the first DMC fetch that comes right after a
        sprite DMA write, which happens when the DMC fetches during a sprite
        DMA.

        The DMC's address counter refreshes its value from its next-value
        nodes (`pcm_+a0` to `pcm_+a14`) during ACLK1, and `ab_use_pcm` joins
        those nodes to the address multiplexer's (`spr_a0` to `spr_a15`). A
        DMC fetch takes the address pins during an ACLK1, so the multiplexer's
        nodes join the counter's loop while it's open, still holding the
        sprite DMA's write address, `$2004`, that `ab_use_spr_w` drove a phase
        before. In rustic6502, some of the counter's bits come out of that
        phase cleared, so the netlist fetches from the wrong address, and
        carries on from it. Which bits depends on the order rustic6502 settles
        nodes in: its default (NMOS) model clears bits 13 and 11 of `$6F80`
        (fetching `$C780` rather than `$EF80`), and its ideal switch model
        clears bits 14, 13, 11, 9 and 8 (fetching `$8480`). Games fetch DMC
        samples during sprite DMAs all the time, and NESdev documents those
        fetches as reading the sample's next byte, so a real 2A03 doesn't do
        this."""
        for cycle in range(1, until):
            if (
                netlist[cycle].phi1["multiplexer:ab_use_pcm"]
                and netlist[cycle - 1].phi2["multiplexer:ab_use_spr_w"]
            ):
                return cycle
        return until

    async def run_cpu(
        self,
        memory: bytes,
        cycles: int,
        stimulus: Sequence[PinChange] = (),
        expected: Sequence[CycleSample] = (),
        compare_from: int = 0,
        probes: Sequence[Probe] | None = None,
    ) -> tuple[list[BusCycle], Divergence | None]:
        await self._power_on_registers()
        try:
            return await super().run_cpu(memory, cycles, stimulus, expected, compare_from, probes)
        finally:
            for handle, _, _ in self._forced:
                handle.value = Release()
            self._forced = []
            self._settling = None

    def _drive(self, half_cycle: int):
        """Make `half_cycle`'s pin changes once it has settled, rather than
        from its start, as rustic6502 does (see `Ricoh2A03Harness._phase`)."""
        self._settling = half_cycle

    def _settled(self, phase: int):
        if self._settling is not None:
            super()._drive(self._settling)
            self._settling = None

    async def _power_on_registers(self):
        """Run `POWER_ON_PROGRAM` on the VHDL, which carries every register
        over from the last run, to give them the values the netlist powers on
        with."""
        cpu = self.cpu
        cpu.release_pins()
        cpu.memory = bytearray(0x10000)
        cpu.load(POWER_ON_ORIGIN, POWER_ON_PROGRAM)
        cpu.set_vector(RESET_VECTOR, POWER_ON_ORIGIN)
        await cpu.reset(self.RESET_CYCLES)
        # Long enough for the frame counter to act on the last write
        await cpu.cycles(WRITE_CYCLES * len(REGISTERS) + 24)

    def _after_reset(self, expected: Sequence[CycleSample]):
        """Give the latches no program can set the netlist's power-on values.

        GHDL doesn't take a deposit into a signal a process drives cleanly,
        so each one is forced instead, until the strobe that loads it has
        been high for a phase: by then the process has worked out its next
        value from the forced one, and releasing it leaves that."""
        if not expected:
            return
        self._forced = []
        for name, handle, strobe, path in self._power_on:
            handle.value = Force(expected[0].phi1[name])
            self._forced.append((handle, strobe, path))

    def _phase_end(self, phase: int):
        loaded = [forced for forced in self._forced if forced[1].value == 1]
        self._releasing = {probe.name for _, _, path in loaded for probe in self.probes.values() if probe.path == path}
        super()._phase_end(phase)
        self._releasing = set()
        for handle, _, _ in loaded:
            handle.value = Release()
        self._forced = [forced for forced in self._forced if forced not in loaded]

    def _record(self, cycle: int, phase: int, differences: list[tuple[str, int | None, int | None]]):
        compared = [difference for difference in differences if difference[0] not in self._releasing]
        super()._record(cycle, phase, compared)

    def _value(self, name: str) -> int | None:
        if name in BOARD_PINS:
            return getattr(self._harness.pins, BOARD_PINS[name])
        return super()._value(name)

    # region Checks

    async def check_clock(self, seed: int, cycles: int, pulses: int = 6) -> str | None:
        """Compare the clock pins with the netlist's, every `CLK` half-cycle,
        for `cycles` CPU cycles, while /RES goes low `pulses` times, for a
        random time from a random half-cycle: Phi1 and Phi2 divide `CLK` by
        12, and `M2` has the same duty cycle, and floats during reset at the
        same level. (The netlist can't drive DBG, so only a retail 2A03's
        `M2` is compared.)

        The netlist's divider powers up in a different state, so its
        half-cycles are matched up with the HDL's from the first fall of
        Phi0 (the start of a Phi1)."""
        rng = random.Random(seed)
        half_cycles = 2 * HALVES_PER_PHASE * cycles
        lead_in = 4 * HALVES_PER_PHASE
        spacing = (half_cycles - lead_in) // pulses
        stimulus: list[PinChange] = []
        for pulse in range(pulses):
            start = lead_in + pulse * spacing + rng.randrange(spacing // 2)
            stimulus += [PinChange(start, "res", 0), PinChange(start + rng.randrange(1, spacing // 2), "res", 1)]
        netlist = run_clock_netlist(lead_in + half_cycles, stimulus)
        first = next(i for i in range(1, len(netlist)) if netlist[i - 1].phi2 == 1 and netlist[i].phi2 == 0)
        if first >= lead_in:
            raise NetlistError(f"The netlist's first Phi1 starts at CLK half-cycle {first}, after the stimulus")
        changes = {change.half_cycle - first: change for change in stimulus}

        # The harness is a CLK half-cycle into a Phi1
        cpu = self._harness
        dut = cpu.chip
        cpu.release_pins()
        board_m2 = int(dut.clock_M2.value)
        ours: list[ClockSample] = []
        for half_cycle in range(half_cycles):
            if half_cycle:
                if half_cycle in changes:
                    change = changes[half_cycle]
                    self._pins[change.pin].value = change.level
                await cpu.clk_halves(1)
            driven = int(dut.output_enable_M2.value)
            board_m2 = int(dut.clock_M2.value) if driven else board_m2
            ours.append(ClockSample(int(dut.clock_CLK.value), int(dut.phi1.value), int(dut.phi2.value), board_m2, driven))
        cpu.release_pins()
        # Finish the cycle, so the harness is at the start of the next Phi1
        await cpu.clk_halves(1)

        for half_cycle, (sample, expected) in enumerate(zip(ours, netlist[first:], strict=False)):
            if sample != expected:
                context = range(max(0, half_cycle - 6), min(len(ours), half_cycle + 3))
                rows = "\n".join(
                    f"  {'!!' if ours[i] != netlist[first + i] else '  '} {i:4}: {ours[i]}, netlist {netlist[first + i]}"
                    for i in context
                )
                resets = ", ".join(f"res={c.level} at {c.half_cycle - first}" for c in stimulus)
                return f"Diverged at CLK half-cycle {half_cycle} (seed {seed}, {resets}):\n{rows}"
        return None

    async def check_apu(self, seed: int, cycles: int, writes: int = 24) -> str | None:
        """Write random values to every register, then run random reads and
        writes of the APU's registers (`$4014` included, now and then), with
        random delays between them, and compare everything for `cycles`
        cycles. The CPU runs with interrupts masked."""
        rng = random.Random(seed)
        body: list[int] = []
        for _ in range(writes):
            body += register_access(rng) + delay(rng) * rng.randrange(2)
        body += jump_here(self.code + len(body))
        registers = random_registers(rng)
        memory, setup = self.image(rng, 0x04, body, registers=registers)
        return await self._run(memory, cycles, f"seed {seed}, {setup}, registers {_registers(registers)}")

    async def check_frame_counter(self, mode: int, parity: int, cycles: int) -> str | None:
        """Write `mode` to `$4017` an even or odd number of cycles after the
        init block (`parity`), then loop, with the IRQ handler acknowledging
        the frame interrupt, for `cycles` cycles."""
        rng = random.Random(mode << 1 | parity)
        body = [0xA5, 0x00] if parity else [0xEA]  # LDA $00 (3 cycles), or NOP (2)
        body += [0xA9, mode, 0x8D, 0x17, 0x40, 0x58]  # LDA #mode, STA $4017, CLI
        body += jump_here(self.code + len(body))
        registers = dict(QUIET) | {0x4015: 0x0F, 0x4017: mode}
        for address in (0x4000, 0x4004, 0x400C):
            registers[address] = 0x0F  # count the length counters down, with a decaying envelope
        for address in (0x4003, 0x4007, 0x400B, 0x400F):
            registers[address] = 0x08  # length 254
        registers[0x4008] = 0x7F
        memory, setup = self._with_irq_handler(rng, body, registers)
        return await self._run(memory, cycles, f"$4017={mode:02X}, parity {parity}, {setup}")

    async def check_sprite_dma(self, seed: int, cycles: int = 600) -> str | None:
        """Start a sprite DMA from a random page, with a random lead-in so it
        starts on either APU phase, with a store, a read-modify-write or a
        double write to `$4014`, and with the DMC fetching now and then."""
        rng = random.Random(seed)
        page = rng.randrange(0x100)
        body = [0xEA] * rng.randrange(3) + [0xA5, 0x00] * rng.randrange(2)
        match rng.randrange(4):
            case 0:
                body += [0xA9, page, 0x8D, 0x14, 0x40]  # LDA #page, STA $4014
            case 1:
                body += [0xA2, page, 0x8E, 0x14, 0x40]  # LDX #page, STX $4014
            case 2:
                body += [0xA2, 0x14, 0xA9, page, 0x9D, 0x00, 0x40]  # STA $4000,X
            case _:
                body += [0xEE, 0x14, 0x40]  # INC $4014: writes the page twice
        # What the CPU tries to do while it's stalled
        body += rng.choice([[0xAD, 0x00, 0x02], [0x8D, 0x00, 0x02], [0xEE, 0x00, 0x02], [0x48], [0x68], [0xEA]])
        body += jump_here(self.code + len(body))
        registers = dict(QUIET)
        if seed % 2:
            # The DMC, fetching at its fastest rate, with a long sample
            registers |= {0x4010: 0x4F, 0x4012: rng.randrange(0x100), 0x4013: 0xFF, 0x4015: 0x10}
        memory, setup = self.image(rng, 0x04, body, registers=registers)
        return await self._run(memory, cycles, f"seed {seed}, page {page:02X}, {setup}")

    async def check_dmc(self, seed: int, cycles: int) -> str | None:
        """Play a random DMC sample, at a random fast rate, looped or not,
        with its IRQ on or off, while the CPU runs random reads, writes and
        read-modify-writes, so the fetches land on every kind of cycle. The
        IRQ handler acknowledges its interrupt."""
        rng = random.Random(seed)
        body = [0x58]  # CLI
        for _ in range(64):
            body += rng.choice([
                [0xAD, 0x00, 0x02], [0x8D, 0x00, 0x02], [0xEE, 0x00, 0x02], [0xA5, 0x10], [0x85, 0x10],
                [0x48], [0x68], [0xEA], [0xAD, 0x15, 0x40], [0xAD, 0x16, 0x40], [0x20, *_after(self, body)],
            ])  # fmt: skip
        body += jump_here(self.code + len(body))
        control = rng.choice([0x80, 0x40, 0xC0, 0x00]) | rng.randrange(12, 16)
        registers = dict(QUIET) | {
            0x4010: control, 0x4011: rng.randrange(0x80), 0x4012: rng.randrange(0x100),
            0x4013: rng.randrange(4), 0x4015: 0x10,
        }  # fmt: skip
        memory, setup = self._with_irq_handler(rng, body, registers)
        return await self._run(memory, cycles, f"seed {seed}, $4010={control:02X}, {setup}")

    async def check_reset(self, seed: int, cycles: int, at: int) -> str | None:
        """Run `check_apu`'s program, but pull /RES low at the start of cycle
        `at` for six and a half cycles, and compare everything after it too.
        The CPU keeps running while /RES is held, on whatever the floating
        pins hold (see `Ricoh2A03Harness`).

        /RES is released at the start of a Phi2. During reset ACLK1 and ACLK2
        are both high in Phi1, and releasing /RES at the start of a Phi1
        races ACLK2's fall: the latches it opens take a few gate delays' worth
        of the APU's next state, which the netlist settles one way, and the
        VHDL can't. During Phi2 both are low."""
        rng = random.Random(seed)
        body: list[int] = []
        for _ in range(24):
            body += register_access(rng) + delay(rng) * rng.randrange(2)
        body += jump_here(self.code + len(body))
        registers = random_registers(rng)
        memory, setup = self.image(rng, 0x04, body, registers=registers)
        stimulus = [PinChange(2 * at, "res", 0), PinChange(2 * at + 13, "res", 1)]
        return await self._run(memory, cycles, f"seed {seed}, /RES at {at}, {setup}", stimulus)

    # endregion

    def _with_irq_handler(
        self, rng: random.Random, body: list[int], registers: Mapping[int, int]
    ) -> tuple[bytes, Setup]:
        memory, setup = self.image(rng, 0x04, body, registers=registers)
        image = bytearray(memory)
        handler = mos_6502_netlist.HANDLER
        image[handler : handler + len(IRQ_HANDLER)] = bytes(IRQ_HANDLER)
        image[0xFFFE], image[0xFFFF] = handler & 0xFF, handler >> 8
        return bytes(image), setup

    async def _run(
        self, memory: bytes, cycles: int, setup: str, stimulus: Sequence[PinChange] = ()
    ) -> str | None:
        netlist = self.run_netlist(memory, cycles, stimulus)
        return await self.compare(memory, netlist, len(netlist), setup, stimulus)


def _registers(registers: Mapping[int, int]) -> str:
    return " ".join(f"{address & 0xFF:02X}={value:02X}" for address, value in registers.items())


def _after(comparison: NetlistComparison, body: list[int]) -> list[int]:
    """A JSR's operand: the instruction right after it, 3 bytes on."""
    target = comparison.code + len(body) + 3
    return [target & 0xFF, target >> 8]


def _power_on_name(probe: Probe) -> str:
    return f"power_on:{probe.path}"


#: `POWER_ON`, traced under names of their own, since two of them share nodes
POWER_ON_TRACE: list[Probe] = [replace(probe, name=_power_on_name(probe)) for probe, _ in POWER_ON]

