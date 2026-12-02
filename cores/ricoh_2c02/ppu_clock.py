"""Drives the pixel clock for the 2C02's entity testbenches.

Everything on the 2C02 except the video phase shifter runs on the pixel clock
(see `timing/pixel_clock.vhdl`): a dot is a PCLK phase followed by a `/PCLK`
phase, each `METACLOCKS_PER_PHASE` metaclock cycles long. On the real chip
each phase is two `CLK` cycles. This driver plays the part of the
`pixel_clock`, so a test can step an entity dot by dot.

It drives whichever of `pclk` and `n_pclk` the entity has, and, if it has
`clock_CLK` and `n_clock_CLK`, the master clock too: two `CLK` cycles per
phase, so `METACLOCKS_PER_PHASE` must be a multiple of four.

Signals passed to `dot()` are set for one phase and cleared afterwards, which
is how a register strobe or a decoder row looks to the entity reading it.
"""

from collections.abc import Callable
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

#: Each phase must be long enough for the longest chain of same-phase latches
#: to settle, one metaclock per latch
METACLOCKS_PER_PHASE = 4
#: The metaclock's period, in ns
METACLOCK_PERIOD = 2

Signals = dict[str, int]


class PixelClock:
    def __init__(
        self, dut: Any, metaclocks_per_phase: int = METACLOCKS_PER_PHASE, drive_pclk: bool = True
    ):
        self.dut = dut
        self.metaclocks_per_phase = metaclocks_per_phase
        #: The pixel clock inputs this driver sets. An entity that makes PCLK
        #: itself (the `pixel_clock`) passes `drive_pclk=False`.
        self.clocks = [name for name in ("pclk", "n_pclk") if drive_pclk and hasattr(dut, name)]
        self.drive_clk = hasattr(dut, "clock_CLK")
        if self.drive_clk:
            assert metaclocks_per_phase % 4 == 0, "Two CLK cycles per phase"
        #: Dots run so far
        self.dots = 0
        #: Called at the end of every phase, with "pclk" or "n_pclk" and the
        #: dot number, while the phase's signals are still set. A test uses
        #: it to record an output dot by dot.
        self.monitors: list[Callable[[str, int], None]] = []

    async def start(self):
        """Start the metaclock, at the end of a `/PCLK` phase."""
        self._set("pclk", 0)
        self._set("n_pclk", 1)
        if self.drive_clk:
            self.dut.clock_CLK.value = 0
            if hasattr(self.dut, "n_clock_CLK"):
                self.dut.n_clock_CLK.value = 1
        cocotb.start_soon(Clock(self.dut.metaclock, METACLOCK_PERIOD, unit="ns").start())
        # Phases change on the falling edge, away from the sampling edge
        await FallingEdge(self.dut.metaclock)

    def _set(self, name: str, value: int):
        if name in self.clocks:
            getattr(self.dut, name).value = value

    async def _phase(self):
        if not self.drive_clk:
            await Timer(self.metaclocks_per_phase * METACLOCK_PERIOD, unit="ns")
            return
        half = self.metaclocks_per_phase // 4
        for _ in range(4):
            value = 1 - int(self.dut.clock_CLK.value)
            self.dut.clock_CLK.value = value
            if hasattr(self.dut, "n_clock_CLK"):
                self.dut.n_clock_CLK.value = 1 - value
            await Timer(half * METACLOCK_PERIOD, unit="ns")

    async def _run_phase(self, phase: str, signals: Signals | None):
        dut = self.dut
        for name, value in (signals or {}).items():
            getattr(dut, name).value = value
        await self._phase()
        for monitor in self.monitors:
            monitor(phase, self.dots)
        for name in signals or {}:
            getattr(dut, name).value = 0

    async def dot(self, pclk: Signals | None = None, n_pclk: Signals | None = None):
        """Run one dot, setting `pclk` during its PCLK phase and `n_pclk`
        during its `/PCLK` phase. Each is cleared at the end of its phase."""
        self._set("n_pclk", 0)
        self._set("pclk", 1)
        await self._run_phase("pclk", pclk)
        self._set("pclk", 0)
        self._set("n_pclk", 1)
        await self._run_phase("n_pclk", n_pclk)
        self.dots += 1

    async def run(self, count: int):
        """Run `count` dots."""
        for _ in range(count):
            await self.dot()
