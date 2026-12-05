"""A cocotb test harness for the whole 2A03 (`ricoh_2a03`).

It's the 6502's harness (see `cores/mos_6502/harness.py`), which runs the chip
one CPU cycle at a time against 64 KiB of memory and records every bus cycle,
with the 2A03's differences:

- It drives the `CLK` pin rather than Phi1 and Phi2, which the 2A03 divides
  from it (see `Ricoh2A03Harness._phase`).
- There's no RDY pin, since the DMA controllers drive the CPU's, and there's a
  DBG pin, held low (retail) unless a test sets `debug`.
- After every cycle it records the channel outputs, so a test can check the
  waveform a program makes, cycle by cycle, and the `/IN0` and `/IN1` pins.
- It models the board's traces: a pin the 2A03 floats keeps what it last
  held (see `BoardPins`), and memory answers whatever the pins hold.

The sprite DMA's writes to `$OAMDATA` show up in the trace as writes, and the
DMC's sample fetches as reads, like any other bus cycle.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

from cores.mos_6502.harness import BusCycle, CpuError, Mos6502Harness

if TYPE_CHECKING:
    from ricoh_2a03 import Ricoh2a03 as DUT

#: The metaclock's period, in ns. Each `CLK` half-cycle lasts one metaclock
#: cycle, the shortest the 2A03 allows, so on an FPGA the metaclock would run
#: at twice the master clock.
METACLOCK_PERIOD = 2
#: `CLK` half-cycles in each of Phi1 and Phi2: the 2A03 divides `CLK` by 12
HALVES_PER_PHASE = 12
#: How many `CLK` half-cycles into a phase the chip has settled (see
#: `Ricoh2A03Harness._phase`)
SETTLE_HALVES = 1


@dataclass(frozen=True)
class Outputs:
    """The channel outputs at the end of a cycle."""

    square0: int
    square1: int
    triangle: int
    noise: int
    dmc: int


@dataclass(frozen=True)
class BoardPins:
    """The pins the 2A03 floats during reset, as the board sees them.

    The chip turns off both of each pin's drivers while /RES is low, and the
    CPU keeps running, so the traces keep their last level, and memory keeps
    answering the address they hold. That's what the Visual 2A03 netlist does
    too, under rustic6502.
    """

    address: int
    #: The R/W pin: True for a read
    read: bool
    #: `OUT0`-`OUT2`, or None while the chip drives them unknown
    out: int | None
    #: `/IN0` and `/IN1`
    in0: int | None
    in1: int | None


class Ricoh2A03Harness(Mos6502Harness):
    def __init__(self, dut: "DUT", debug: bool = False):
        # The 6502 harness only touches pins the 2A03 has too, once
        # `_idle_pins` is overridden
        super().__init__(cast(Any, dut))
        self.chip = dut
        self.debug = debug
        #: The channel outputs after each cycle, in step with `trace` (except
        #: while `run_until` holds a cycle back)
        self.outputs: list[Outputs] = []
        #: The `/IN0` and `/IN1` pins at the end of each cycle, in step with
        #: `trace`
        self.input_strobes: list[tuple[int | None, int | None]] = []
        #: The pins the 2A03 floats during reset, as the board last saw them
        self.pins = BoardPins(address=0, read=True, out=None, in0=1, in1=1)
        #: Called as each phase settles, with the phase (1 or 2), so that a
        #: test can change the input pins (see `_phase`)
        self.on_phase_settled: Callable[[int], None] | None = None
        #: The level the harness last drove `CLK` to
        self._clk = 0
        self._half_cycle = Timer(METACLOCK_PERIOD, unit="ns")

    async def start(self):
        """Start the metaclock, with every pin idle, and run `CLK` until a CPU
        cycle starts, as the board sees it: M2 falls. The 2A03 can power up
        anywhere in its cycle, and carries on from where the last test left
        it. This leaves the harness a `CLK` half-cycle into Phi1, where each
        `cycle()` starts (see `_phase`)."""
        dut = self.chip
        self._idle_pins()
        level = dut.clock_CLK.value
        self._clk = int(level) if level.is_resolvable else 0
        dut.clock_CLK.value = self._clk
        cocotb.start_soon(Clock(dut.metaclock, METACLOCK_PERIOD, unit="ns").start())
        # CLK changes on the metaclock's falling edge, half a cycle away from
        # the rising edge that samples it
        await FallingEdge(dut.metaclock)
        m2 = None
        for _ in range(4 * HALVES_PER_PHASE):
            await self.clk_halves(1)
            previous, m2 = m2, int(dut.clock_M2.value)
            if previous == 1 and m2 == 0:
                return
        raise CpuError("M2 never fell")

    async def clk_halves(self, count: int):
        """Run `count` half-cycles of `CLK`, each a metaclock cycle long."""
        dut = self.chip
        for _ in range(count):
            self._clk ^= 1
            dut.clock_CLK.value = self._clk
            await self._half_cycle

    def _idle_pins(self):
        dut = self.chip
        dut.reset_pin_n_RES.value = 1
        dut.irq_pin_n_IRQ.value = 1
        dut.nmi_pin_n_NMI.value = 1
        dut.debug_pin_DBG.value = int(self.debug)
        dut.data_in.value = 0

    async def _run_cycle(self) -> BusCycle:
        """Run a cycle like the 6502's harness, through the board's pins.

        Memory answers the pins as each phase settles (see `_phase`): it
        drives the data pins for a read as Phi1 settles, and stores a write
        as Phi2 does, though the harness waits for the end of each phase. The
        cycle's record is the pins as Phi2 ends. The data pins are the chip's
        byte while it drives them (it's writing), and otherwise the last byte
        memory put on them, which they keep until something drives them
        again.

        The outputs and `/IN` pins are recorded here rather than in
        `cycle()`, which can hand back a cycle `run_until` held back without
        running a new one."""
        dut = self.chip
        read = await self._phase(1)
        sync = bool(self._resolve(dut.sync_SYNC.value, "SYNC"))
        await self._next_phase()
        if read.read:
            dut.data_in.value = self.memory[read.address]

        written = await self._phase(2)
        if dut.output_enable_data.value == 1:
            data = self._resolve(dut.data_out.value, f"data written to {written.address:04X}")
        else:
            data = int(dut.data_in.value)
        if not written.read:
            self.memory[written.address] = data
        self.outputs.append(Outputs(
            square0=int(dut.output_SQA.value),
            square1=int(dut.output_SQB.value),
            triangle=int(dut.output_TRI.value),
            noise=int(dut.output_RND.value),
            dmc=int(dut.output_DMC.value),
        ))
        self.input_strobes.append((self.pins.in0, self.pins.in1))
        await self._next_phase()
        return BusCycle(self.pins.address, self.pins.read, data, sync)

    async def _phase(self, phase: int) -> BoardPins:
        """Run Phi1 or Phi2 up to just before it ends, updating `pins`.
        Returns the pins as the phase settled.

        A phase is 12 `CLK` half-cycles, starting as `CLK` falls. The divider
        changes Phi0 on the metaclock edge in the first, and the latches take
        the new phase from the second on. So the harness's phases start once
        the first has run (see `_next_phase`): a pin a test changes between
        cycles reaches the latches along with the new phase, as with the
        6502's harness. This runs the 11 other half-cycles.

        The phase settles `SETTLE_HALVES` into it, once the latches have
        taken it and set the pins up. Then the pins are recorded, and
        `on_phase_settled` can change the input pins, so that a change to
        /RES floats the pins only after the edge has driven them, as on the
        netlist. rustic6502 runs the netlist's divider too, toggling `CLK` 12
        times per phase, and its phases end on the toggle that changes Phi0,
        so it applies a stimulus once that edge has settled, with the rest of
        the phase to go.

        The phase ends just before `CLK` falls, when the pins are recorded
        again (the board takes them back if the chip drives them, as /RES
        might have been released) and `on_phase_end` is called."""
        dut = self.chip
        await self.clk_halves(SETTLE_HALVES)
        if dut.output_enable_pins.value == 1:
            self.pins = self._chip_pins()
        settled = self.pins
        if self.on_phase_settled is not None:
            self.on_phase_settled(phase)
        await self.clk_halves(HALVES_PER_PHASE - SETTLE_HALVES - 1)
        if dut.output_enable_pins.value == 1:
            self.pins = self._chip_pins()
        if self.on_phase_end is not None:
            self.on_phase_end(phase)
        return settled

    async def _next_phase(self):
        """Run the first half-cycle of the next phase: `CLK` falls, and the
        divider changes Phi0, though no latch has taken the new phase yet."""
        await self.clk_halves(1)

    def _chip_pins(self) -> BoardPins:
        """The pins the chip drives now."""
        dut = self.chip
        return BoardPins(
            address=self._resolve(dut.address.value, "address"),
            read=bool(self._resolve(dut.read_not_write_R_NOT_W.value, "R/W")),
            out=_level(dut.out_pins_OUT.value),
            in0=_level(dut.in0_pin_n_IN0.value),
            in1=_level(dut.in1_pin_n_IN1.value),
        )

    async def reset(self, held_cycles: int = 4) -> list[BusCycle]:
        sequence = await super().reset(held_cycles)
        self.outputs.clear()
        self.input_strobes.clear()
        return sequence


def _level(value: Any) -> int | None:
    return int(value) if value.is_resolvable else None
