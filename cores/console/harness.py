"""A cocotb test harness for the whole console (`motherboard` and `console`).

The harness plays the part of the world outside the board:

- It runs the metaclock and the master clock, one metaclock cycle per half
  of `CLK`, the fastest both chips allow, and holds the reset button for the
  first few CPU cycles.
- It plugs a standard controller (`StandardController`) into each port.
- It records every CPU bus cycle as `M2` falls, from the board's view of the
  pins: the address and R/W the board holds, and the byte on the data bus.
  A program reports its results by writing them to `RESULTS`, which nothing
  on an NROM board answers (on SxROM it's PRG RAM), so tests can check what
  the CPU computed without peeking at RAM.

Subclasses supply the cartridge: `MotherboardHarness` models an NROM
cartridge in Python on the motherboard's connector, and `ConsoleHarness`
answers the ROM ports of the board in the design. Both answer as late as the
ULX3S target's block RAM does (`ROM_LATENCY`).
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, First, ReadOnly, RisingEdge, Timer

#: The metaclock's period, in ns
METACLOCK_NS = 2
#: `CLK` toggles every metaclock cycle
CLK_NS = 2 * METACLOCK_NS
#: How long after its address a ROM answers, in metaclock cycles
ROM_LATENCY = 2
#: A CPU cycle is twelve `CLK` cycles
CPU_CYCLE_NS = 12 * CLK_NS
#: Where programs write their results
RESULTS = 0x6000

NMI_VECTOR = 0xFFFA
RESET_VECTOR = 0xFFFC
IRQ_VECTOR = 0xFFFE

#: The buttons, by the bit the controller reports them in (A first)
A, B, SELECT, START, UP, DOWN, LEFT, RIGHT = (1 << bit for bit in range(8))


class ConsoleError(AssertionError):
    pass


@dataclass(frozen=True)
class BusCycle:
    """One CPU cycle, as the board sees it."""

    address: int
    #: True for a read (the R/W pin)
    read: bool
    #: The byte on the data bus
    data: int

    def __str__(self) -> str:
        return f"{'read ' if self.read else 'write'} {self.address:04X} {self.data:02X}"


class StandardController:
    """A standard controller: a 4021 shift register, loaded from the buttons
    while the strobe (`OUT0`) is high, and shifted toward D0 as the port's
    clock rises at the end of each read. Its serial input is grounded, so
    once all eight buttons are out, it reports every button pressed. A
    pressed button pulls its line low, and the console's buffer inverts it.
    Only D0 is connected: D3 and D4 float high."""

    def __init__(self, out_pins: Any, clock: Any, data: Any):
        self.out_pins = out_pins
        self.clock = clock
        self.data = data
        #: The buttons held down, A in bit 0 (see `A` to `RIGHT`)
        self.buttons = 0
        #: The 4021's contents, as the line levels, D0's next level in bit 0
        self._register = 0xFF
        self._clock = 1

    def start(self):
        self._update()
        cocotb.start_soon(self._run())

    async def _run(self):
        while True:
            await watch(self.out_pins, self.clock)
            self._update()

    def _update(self):
        out, clock = self.out_pins.value, self.clock.value
        clock = int(clock) if clock.is_resolvable else 1
        if out.is_resolvable and int(out) & 1:
            self._register = ~self.buttons & 0xFF
        elif clock and not self._clock:
            self._register >>= 1
        self._clock = clock
        self.data.value = 0b11110 | (self._register & 1)


def watch(*signals: Any) -> First:
    """A trigger for any of `signals` changing."""
    return First(*(signal.value_change for signal in signals))


class BoardHarness:
    """What both harnesses share: clocks, reset, controllers and the bus
    record. `dut` is the toplevel, and `board` the motherboard in it."""

    def __init__(self, dut: Any, board: Any):
        self.dut = dut
        self.board = board
        #: Every CPU cycle since the last reset
        self.trace: list[BusCycle] = []
        self.controller_1 = StandardController(dut.out_pins_OUT, dut.controller_1_clock, dut.controller_1_data)
        self.controller_2 = StandardController(dut.out_pins_OUT, dut.controller_2_clock, dut.controller_2_data)

    # region Clocks, reset and the bus

    async def start(self, reset_cycles: int = 4):
        """Start the clocks, with the reset button held for `reset_cycles`
        CPU cycles."""
        dut = self.dut
        dut.reset_button_n.value = 0
        dut.clock_CLK.value = 0
        self._start_cartridge()
        cocotb.start_soon(Clock(dut.metaclock, METACLOCK_NS, unit="ns").start())
        # CLK changes on the metaclock's falling edge, away from the rising
        # edge that samples it
        await FallingEdge(dut.metaclock)
        cocotb.start_soon(Clock(dut.clock_CLK, CLK_NS, unit="ns").start(start_high=False))
        self.controller_1.start()
        self.controller_2.start()
        cocotb.start_soon(self._record_bus())
        await self.reset(reset_cycles)

    async def reset(self, cycles: int = 4):
        """Hold the reset button for `cycles` CPU cycles, and clear the
        trace."""
        self.dut.reset_button_n.value = 0
        await self.idle(cycles)
        self.trace.clear()
        self.dut.reset_button_n.value = 1

    async def idle(self, cycles: int = 1):
        await Timer(cycles * CPU_CYCLE_NS, unit="ns")

    async def _record_bus(self):
        board = self.board
        while True:
            await FallingEdge(board.board_M2)
            await ReadOnly()
            self.trace.append(BusCycle(
                address=_resolve(board.board_address.value, "address"),
                read=bool(_resolve(board.board_R_NOT_W.value, "R/W")),
                data=_resolve(board.keeper_DB.value, "data bus"),
            ))
            await RisingEdge(board.board_M2)

    def writes(self, address: int) -> list[int]:
        """The bytes written to `address` since the last reset."""
        return [cycle.data for cycle in self.trace if not cycle.read and cycle.address == address]

    def results(self) -> list[int]:
        """The bytes the program has written to `RESULTS`."""
        return self.writes(RESULTS)

    async def run_until_results(self, count: int, max_cycles: int = 200_000, step: int = 256) -> list[int]:
        """Run until the program has written `count` results, and return
        them."""
        for _ in range(0, max_cycles, step):
            results = self.results()
            if len(results) >= count:
                return results
            await self.idle(step)
        raise ConsoleError(f"Only {len(self.results())} of {count} results after {max_cycles} cycles")

    # endregion

    # region Cartridge

    def _start_cartridge(self):
        raise NotImplementedError

    def _serve_rom(self, address: Any, data: Any, contents: Callable[[], bytearray]):
        """Answer `address` on `data` from a ROM, `ROM_LATENCY` metaclock
        cycles later. A ROM ignores the address bits above its size."""

        async def answer(byte: int):
            # Between metaclock edges, so there's no question which one
            # samples it first
            await Timer(ROM_LATENCY * METACLOCK_NS + METACLOCK_NS // 2, unit="ns")
            data.value = byte

        def update():
            rom, value = contents(), address.value
            cocotb.start_soon(answer(rom[int(value) % len(rom)] if value.is_resolvable else 0xFF))

        update()
        cocotb.start_soon(self._serve(update, address))

    async def _serve(self, update: Callable[[], None], *signals: Any):
        """Call `update` whenever any of `signals` changes."""
        while True:
            await watch(*signals)
            update()

    # endregion


def _resolve(value: Any, name: str) -> int:
    if not value.is_resolvable:
        raise ConsoleError(f"{name} is {value}")
    return int(value)


class Assembler:
    """Just enough of a 6502 assembler for test programs: bytes, labels,
    and branches and jumps to labels."""

    def __init__(self, origin: int):
        self.origin = origin
        self.code = bytearray()
        self.labels: dict[str, int] = {}
        #: (offset, label, kind): "rel" for a branch, "abs" for an address
        self._fixups: list[tuple[int, str, str]] = []

    @property
    def here(self) -> int:
        return self.origin + len(self.code)

    def label(self, name: str) -> "Assembler":
        self.labels[name] = self.here
        return self

    def emit(self, *data: int) -> "Assembler":
        self.code.extend(data)
        return self

    def absolute(self, opcode: int, address: int) -> "Assembler":
        return self.emit(opcode, address & 0xFF, address >> 8)

    def lda_imm(self, value: int) -> "Assembler":
        return self.emit(0xA9, value)

    def ldx_imm(self, value: int) -> "Assembler":
        return self.emit(0xA2, value)

    def lda(self, address: int) -> "Assembler":
        return self.absolute(0xAD, address)

    def sta(self, address: int) -> "Assembler":
        return self.absolute(0x8D, address)

    def lda_x(self, address: int) -> "Assembler":
        return self.absolute(0xBD, address)

    def sta_x(self, address: int) -> "Assembler":
        return self.absolute(0x9D, address)

    def inx(self) -> "Assembler":
        return self.emit(0xE8)

    def bit(self, address: int) -> "Assembler":
        return self.absolute(0x2C, address)

    def branch(self, opcode: int, label: str) -> "Assembler":
        self._fixups.append((len(self.code) + 1, label, "rel"))
        return self.emit(opcode, 0)

    def bpl(self, label: str) -> "Assembler":
        return self.branch(0x10, label)

    def bne(self, label: str) -> "Assembler":
        return self.branch(0xD0, label)

    def jmp(self, label: str) -> "Assembler":
        self._fixups.append((len(self.code) + 1, label, "abs"))
        return self.emit(0x4C, 0, 0)

    def assemble(self) -> bytes:
        for offset, label, kind in self._fixups:
            target = self.labels[label]
            if kind == "rel":
                delta = target - (self.origin + offset + 1)
                assert -128 <= delta < 128, f"Branch to {label} out of range"
                self.code[offset] = delta & 0xFF
            else:
                self.code[offset : offset + 2] = target.to_bytes(2, "little")
        return bytes(self.code)


class Cartridge:
    """An NROM cartridge's ROMs: 32 KiB of PRG (16 KiB mirrored for NROM-128)
    and 8 KiB of CHR. Another board's test can replace either with its own,
    of any power of two."""

    def __init__(self):
        self.prg = bytearray(0x8000)
        self.chr = bytearray(0x2000)

    def load(self, address: int, data: Iterable[int]):
        """Copy bytes into PRG ROM, by CPU address on NROM-256
        ($8000-$FFFF). NROM-128 only has the first half, which the CPU sees
        at both $8000 and $C000."""
        data = bytes(data)
        offset = address - 0x8000
        self.prg[offset : offset + len(data)] = data

    def set_vector(self, vector: int, target: int):
        """Point a vector at `target`, in both 16 KiB halves, so it works
        for NROM-128 too."""
        for offset in (vector - 0x8000, vector - 0xC000):
            self.prg[offset] = target & 0xFF
            self.prg[offset + 1] = target >> 8


class MotherboardHarness(BoardHarness):
    """The harness for the motherboard on its own: the cartridge is modeled
    here, on the connector. It's NROM, like the `nrom` entity: PRG ROM on
    `/ROMSEL`, CHR ROM while PA13 is low and `/RD` is low, and `CIRAM A10`
    from PA10 or PA11."""

    def __init__(self, dut: Any, mirroring: str = "vertical"):
        super().__init__(dut, dut)
        assert mirroring in ("vertical", "horizontal")
        self.mirroring = mirroring
        self.cartridge = Cartridge()

    def _start_cartridge(self):
        dut = self.dut
        dut.cart_n_IRQ.value = 1
        # The board ignores the ROMs' data while they're not enabled
        self._serve_rom(dut.cart_cpu_address, dut.cart_cpu_data_in, lambda: self.cartridge.prg)
        self._serve_rom(dut.cart_ppu_address, dut.cart_ppu_data_in, lambda: self.cartridge.chr)
        self._enable_prg()
        self._enable_chr()
        cocotb.start_soon(self._serve(self._enable_prg, dut.cart_n_ROMSEL))
        cocotb.start_soon(self._serve(self._enable_chr, dut.cart_ppu_address, dut.cart_n_RD))

    def _enable_prg(self):
        n_romsel = self.dut.cart_n_ROMSEL.value
        self.dut.cart_cpu_data_enable.value = int(n_romsel.is_resolvable and int(n_romsel) == 0)

    def _enable_chr(self):
        dut = self.dut
        address, n_rd = dut.cart_ppu_address.value, dut.cart_n_RD.value
        if not address.is_resolvable:
            dut.cart_ppu_data_enable.value = 0
            dut.cart_CIRAM_A10.value = 0
            dut.cart_CIRAM_n_CE.value = 1
            return
        pa = int(address)
        selected = n_rd.is_resolvable and int(n_rd) == 0 and not pa & 0x2000
        dut.cart_ppu_data_enable.value = int(selected)
        dut.cart_CIRAM_A10.value = (pa >> (11 if self.mirroring == "horizontal" else 10)) & 1
        dut.cart_CIRAM_n_CE.value = int(not pa & 0x2000)


class ConsoleHarness(BoardHarness):
    """The harness for the whole console: the cartridge board is in the
    design, and this answers its ROM ports."""

    def __init__(self, dut: Any):
        super().__init__(dut, dut.board)
        self.cartridge = Cartridge()

    def _start_cartridge(self):
        dut = self.dut
        self._serve_rom(dut.prg_rom_address, dut.prg_rom_data, lambda: self.cartridge.prg)
        self._serve_rom(dut.chr_rom_address, dut.chr_rom_data, lambda: self.cartridge.chr)
