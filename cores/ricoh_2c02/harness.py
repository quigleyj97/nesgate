"""A cocotb test harness for the whole 2C02 (`ricoh_2c02`).

The harness plays the part of the rest of an NES around the PPU:

- It runs the metaclock and the `CLK` pin, one metaclock cycle per half of
  `CLK`, so a dot is `DOT_NS` long (see `notes/clocks.md`).
- It plays the CPU's side of the register interface. A CPU cycle is twelve
  `CLK` cycles, and `/CS` is low during the last 7.5 of them, which is how
  the NES's 74LS139 decodes M2 and the address. `read()` and `write()` each
  run one CPU cycle on a register, and `idle()` runs cycles that don't touch
  the PPU, so the CPU's cycles stay on the same grid against the PPU's dots.
- It models the VRAM side of a cartridge with 8 KiB of CHR and the console's
  2 KiB of nametable RAM (mirrored horizontally or vertically): the address
  latch (a 74LS373, transparent while ALE is high), and memory answering
  `/RD` and storing on `/WR`. The AD pins are a wired-AND of what the PPU and
  memory drive, which is fed back to the PPU as `address_data_in`.

Frame position comes from the PPU's own H and V counters, read through the
hierarchy (`h_counter`, `v_counter`), since the CPU side has no way to see it.
"""

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, First, Timer

if TYPE_CHECKING:
    from ricoh_2c02 import Ricoh2c02 as DUT

#: The metaclock's period, in ns
METACLOCK_NS = 2
#: `CLK` toggles every metaclock cycle
CLK_NS = 2 * METACLOCK_NS
#: A dot is four `CLK` cycles
DOT_NS = 4 * CLK_NS
#: An NTSC CPU cycle is twelve `CLK` cycles (three dots)
CPU_CYCLE_NS = 12 * CLK_NS
#: `/CS` is high for the first 4.5 `CLK` cycles of a CPU cycle
CS_HIGH_NS = 18
DOTS_PER_LINE = 341
LINES_PER_FRAME = 262
PRE_RENDER_LINE = 261

PPUCTRL = 0
PPUMASK = 1
PPUSTATUS = 2
OAMADDR = 3
OAMDATA = 4
PPUSCROLL = 5
PPUADDR = 6
PPUDATA = 7


class PpuError(AssertionError):
    pass


def _resolve(value: Any, name: str) -> int:
    if not value.is_resolvable:
        raise PpuError(f"{name} is {value}")
    return int(value)


class Ricoh2C02Harness:
    def __init__(self, dut: "DUT", mirroring: str = "vertical"):
        self.dut = dut
        assert mirroring in ("vertical", "horizontal")
        self.mirroring = mirroring
        #: The cartridge's CHR, at $0000-$1FFF
        self.chr = bytearray(0x2000)
        #: The console's nametable RAM (CIRAM)
        self.ciram = bytearray(0x800)
        #: The 74LS373 address latch
        self.latch = 0
        #: Every VRAM write the PPU made, as (address, value)
        self.vram_writes: list[tuple[int, int]] = []
        #: When set, every VRAM read the PPU starts is recorded here, as
        #: (scanline, dot, address), the position read from the counters
        self.vram_reads: list[tuple[int, int, int]] | None = None
        #: The write in progress while `/WR` is low, stored when it rises
        self._pending_write: tuple[int, int] | None = None
        self._reading = False
        #: Called after every bus update, for tests that watch the pins
        self.bus_monitors: list[Callable[[], None]] = []

    # region Memory

    def _ciram_index(self, address: int) -> int:
        table = (address >> 10) & 3
        if self.mirroring == "vertical":
            page = table & 1
        else:
            page = table >> 1
        return (page << 10) | (address & 0x3FF)

    def peek(self, address: int) -> int:
        """Read VRAM the way the cartridge decodes it: CHR below $PPUCTRL, and
        the nametable RAM, mirrored, everywhere above (including under the
        palette at $3F00-$3FFF, which the PPU reads into its buffer)."""
        address &= 0x3FFF
        if address < 0x2000:
            return self.chr[address]
        return self.ciram[self._ciram_index(address)]

    def poke(self, address: int, value: int):
        address &= 0x3FFF
        if address < 0x2000:
            self.chr[address] = value
        else:
            self.ciram[self._ciram_index(address)] = value

    # endregion

    # region Clocks and pins

    async def start(self):
        """Start the metaclock and `CLK`, with every input pin idle, and hold
        the PPU in reset for two CPU cycles."""
        dut = self.dut
        dut.clock_CLK.value = 0
        dut.reset_pin_n_RES.value = 0
        dut.read_not_write_R_NOT_W.value = 1
        dut.register_select_RS.value = 0
        dut.chip_select_pin_n_CS.value = 1
        dut.data_in.value = 0xFF
        dut.address_data_in.value = 0xFF
        dut.ext_in.value = 0
        cocotb.start_soon(Clock(dut.metaclock, METACLOCK_NS, unit="ns").start())
        # Inputs change on the metaclock's falling edge, away from the rising
        # edge that samples them
        await FallingEdge(dut.metaclock)
        cocotb.start_soon(Clock(dut.clock_CLK, CLK_NS, unit="ns").start(start_high=False))
        cocotb.start_soon(self._serve_bus())
        await self.idle(2)
        dut.reset_pin_n_RES.value = 1

    async def reset(self, cycles: int = 2):
        """Hold `/RES` low for `cycles` CPU cycles. The pixel clock stops
        during reset, so the timing generator's latches hold: reset on the
        pre-render line, and RESCL, still high, clears the reset flip-flop
        as soon as `/RES` goes high."""
        self.dut.reset_pin_n_RES.value = 0
        await self.idle(cycles)
        self.dut.reset_pin_n_RES.value = 1

    async def _serve_bus(self):
        dut = self.dut
        watched = [
            dut.address_latch_enable_ALE,
            dut.read_pin_n_RD,
            dut.write_pin_n_WR,
            dut.address_data_out,
            dut.address_high,
        ]
        while True:
            await First(*(signal.value_change for signal in watched))
            self._update_bus()

    def _update_bus(self):
        dut = self.dut
        values = (
            dut.address_latch_enable_ALE.value,
            dut.read_pin_n_RD.value,
            dut.write_pin_n_WR.value,
            dut.address_data_out.value,
            dut.address_high.value,
        )
        if not all(value.is_resolvable for value in values):
            return
        ale, n_rd, n_wr, ad_out, high = (int(value) for value in values)
        address = (high << 8) | self.latch
        reading = n_rd == 0
        if reading and not self._reading and self.vram_reads is not None:
            self.vram_reads.append((self.scanline(), self.dot(), address))
        self._reading = reading
        bus = ad_out & (self.peek(address) if reading else 0xFF)
        if ale:
            self.latch = bus
        dut.address_data_in.value = bus
        if n_wr == 0:
            self._pending_write = ((high << 8) | self.latch, bus)
        elif self._pending_write is not None:
            self.vram_writes.append(self._pending_write)
            self.poke(*self._pending_write)
            self._pending_write = None
        for monitor in self.bus_monitors:
            monitor()

    def scanline(self) -> int:
        """The scanline the V counter is on."""
        return _resolve(self.dut.v_counter.value, "V counter")

    def dot(self) -> int:
        """The dot the H counter is on."""
        return _resolve(self.dut.h_counter.value, "H counter")

    # endregion

    # region CPU side

    async def _cpu_cycle(self, register: int | None, value: int | None) -> int | None:
        """Run one CPU cycle. With a register, `/CS` goes low for the end of
        the cycle, and `value` is written (or, if it's None, the register is
        read and its value returned)."""
        dut = self.dut
        if register is None:
            await Timer(CPU_CYCLE_NS, unit="ns")
            return None
        dut.register_select_RS.value = register
        dut.read_not_write_R_NOT_W.value = int(value is None)
        await Timer(CS_HIGH_NS, unit="ns")
        dut.chip_select_pin_n_CS.value = 0
        if value is not None:
            dut.data_in.value = value
        await Timer(CPU_CYCLE_NS - CS_HIGH_NS - METACLOCK_NS, unit="ns")
        result = None
        if value is None:
            result = _resolve(dut.data_out.value, f"read of $200{register}")
        await Timer(METACLOCK_NS, unit="ns")
        dut.chip_select_pin_n_CS.value = 1
        dut.read_not_write_R_NOT_W.value = 1
        dut.data_in.value = 0xFF
        return result

    async def write(self, register: int, value: int):
        """Write a register in one CPU cycle."""
        await self._cpu_cycle(register & 7, value)

    async def read(self, register: int) -> int:
        """Read a register in one CPU cycle."""
        result = await self._cpu_cycle(register & 7, None)
        assert result is not None
        return result

    async def idle(self, cycles: int = 1):
        """Run CPU cycles that don't touch the PPU."""
        await Timer(cycles * CPU_CYCLE_NS, unit="ns")

    async def set_address(self, address: int):
        """Point v at `address` through $PPUADDR."""
        await self.write(PPUADDR, (address >> 8) & 0x3F)
        await self.write(PPUADDR, address & 0xFF)

    async def write_vram(self, address: int, data: bytes | list[int]):
        """Write bytes through $PPUDATA, from `address` on, incrementing as
        $PPUCTRL bit 2 says, four CPU cycles apart, as `STA $PPUDATA` does. (Two
        `$PPUDATA` accesses within a few dots of each other merge into one.)"""
        await self.set_address(address)
        for value in data:
            await self.write(PPUDATA, value)
            await self.idle(3)

    async def read_vram(self, address: int, count: int) -> list[int]:
        """Read `count` bytes through $PPUDATA from `address`, four CPU cycles
        apart. The first comes from the read buffer, so it's stale unless
        `address` is in the palette."""
        await self.set_address(address)
        values = []
        for _ in range(count):
            values.append(await self.read(PPUDATA))
            await self.idle(3)
        return values

    async def write_oam(self, address: int, data: bytes | list[int]):
        """Write bytes through $OAMADDR and $OAMDATA, two CPU cycles apart, as the
        sprite DMA does."""
        await self.write(OAMADDR, address)
        for value in data:
            await self.write(OAMDATA, value)
            await self.idle(1)

    async def run_until(self, scanline: int, dot: int, max_cycles: int = 40000):
        """Idle whole CPU cycles until the counters reach or have just passed
        `scanline`, `dot` (within a CPU cycle, three dots)."""
        target = scanline * DOTS_PER_LINE + dot
        for _ in range(max_cycles):
            now = self.scanline() * DOTS_PER_LINE + self.dot()
            ahead = target - now
            if 0 <= -ahead < 3:
                return
            dots = ahead % (DOTS_PER_LINE * LINES_PER_FRAME)
            # Skip most of the way with one timer, to keep the run fast
            cycles = max(1, dots // 3 - 2)
            await self.idle(cycles)
        raise PpuError(f"Never reached scanline {scanline}, dot {dot}")

    async def wait_for_vblank(self, max_cycles: int = 40000) -> int:
        """Poll $PPUSTATUS until its VBlank flag reads set. Returns the CPU cycles
        it took."""
        for cycle in range(max_cycles):
            if await self.read(PPUSTATUS) & 0x80:
                return cycle
        raise PpuError("No VBlank")

    # endregion

    def interrupt(self) -> bool:
        """True while `/INT` is pulled low."""
        return _resolve(self.dut.interrupt_pin_n_INT.value, "/INT") == 0
