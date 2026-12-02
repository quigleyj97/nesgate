"""The timing generator's outputs, as the sprite logic sees them, for the
sprite testbenches.

The 2C02's timing generator decodes the H counter with the H decoder's PLA,
and latches each row it uses twice, once in `/PCLK` and once in PCLK, so its
outputs show the row for the previous dot (see `timing/hv_decoder.vhdl`).
`H0'` and `H2'` are latched once, during `/PCLK`, so they change halfway
through a dot. The rows the sprite logic uses, on NTSC:

| Row | Dots         | Signal                     |
|-----|--------------|----------------------------|
| 2   | 65           | S_EV                       |
| 5   | 339          | Z_HPOS, EVAL               |
| 6   | 63           | EVAL                       |
| 7   | 255          | EVAL                       |
| 8   | 0-63         | I_OAM2                     |
| 9   | 256-319      | OBJ_READ                   |
| 10  | 0-255        | VIS (cut off in VBlank too)|
| 11  | 0-1 of every 8 | F_NT                     |

All of them are cut off while rendering is off (BLNK). A dot is numbered by
the H counter's value during it, which matches NESdev's dot numbering: the
temp OAM is cleared on dots 1-64, the sprites evaluated on 65-256, and
fetched on 257-320.

`Ppu` steps the dots, sets these signals for each phase, and does the CPU's
register accesses on top.
"""

from collections.abc import Callable
from typing import Any

from cores.ricoh_2c02.ppu_clock import PixelClock

DOTS_PER_LINE = 341
LINES_PER_FRAME = 262
PRE_RENDER_LINE = 261

Signals = dict[str, int]


def blanked(line: int, rendering: bool) -> bool:
    """BLNK: rendering is off, or it's vertical blank (lines 240-260)."""
    return not rendering or 240 <= line <= 260


def vertical_blank(line: int) -> bool:
    """VB: lines 240-261, the pre-render line included."""
    return line >= 240


def rows(h: int, line: int, rendering: bool) -> dict[str, bool]:
    """The H decoder rows the sprite logic uses, for dot `h`."""
    on = not blanked(line, rendering)
    return {
        "S_EV": on and h == 65,
        "Z_HPOS": on and h == 339,
        "EVAL": on and h in (63, 255, 339),
        "I_OAM2": on and h <= 63,
        "OBJ_READ": on and 256 <= h <= 319,
        "VIS": on and not vertical_blank(line) and h <= 255,
        "F_NT": on and h % 8 in (0, 1),
    }


PORTS = {
    "S_EV": "start_eval_S_EV",
    "Z_HPOS": "clear_hpos_Z_HPOS",
    "EVAL": "eval_boundary_EVAL",
    "I_OAM2": "init_temp_I_OAM2",
    "OBJ_READ": "object_read_OBJ_READ",
    "VIS": "visible_VIS",
    "F_NT": "fetch_name_table_F_NT",
}


def phases(h: int, line: int, rendering: bool) -> tuple[Signals, Signals]:
    """The signals during dot `h` of `line`: one dict for its PCLK phase and
    one for its `/PCLK` phase."""
    previous = (h - 1) % DOTS_PER_LINE
    delayed = rows(previous, line, rendering)
    common: Signals = {PORTS[name]: int(value) for name, value in delayed.items()}
    common["blank_BLNK"] = int(blanked(line, rendering))
    common["clear_flags_RESCL"] = int(line == PRE_RENDER_LINE)
    common["v_in"] = line & 0xFF
    common["h_delayed_H_DD"] = previous & 0x3F
    common["h0_delayed_H0_DD"] = previous & 1
    pclk = dict(common)
    pclk["h0_delayed_H0_D"] = previous & 1
    pclk["h2_delayed_H2_D"] = (previous >> 2) & 1
    n_pclk = dict(common)
    n_pclk["h0_delayed_H0_D"] = h & 1
    n_pclk["h2_delayed_H2_D"] = (h >> 2) & 1
    return pclk, n_pclk


class Ppu:
    """Steps a sprite entity through lines and dots."""

    def __init__(self, dut: Any):
        self.dut = dut
        self.clock = PixelClock(dut)
        self.line = 241
        self.h = 0
        self.rendering = True
        #: Called before each dot with (line, h); returns signals to set for
        #: both of the dot's phases, on top of the timing
        self.drive: list[Callable[[int, int], Signals]] = []
        #: Likewise, but returns one dict for the PCLK phase and one for the
        #: `/PCLK` phase, for a signal that a `/PCLK` latch makes, like CLPO
        self.drive_phases: list[Callable[[int, int], tuple[Signals, Signals]]] = []
        #: Called after each dot's `/PCLK` with (line, h)
        self.watch: list[Callable[[int, int], None]] = []

    def _filter(self, signals: Signals) -> Signals:
        return {name: value for name, value in signals.items() if hasattr(self.dut, name)}

    async def start(self):
        for name in self._filter(phases(0, self.line, self.rendering)[0]):
            getattr(self.dut, name).value = 0
        for name in ("write_W3", "write_W4", "read_R2", "read_R4"):
            if hasattr(self.dut, name):
                getattr(self.dut, name).value = 0
        if hasattr(self.dut, "bus_DB_in"):
            self.dut.bus_DB_in.value = 0
        await self.clock.start()

    async def dot(self, extra: Signals | None = None):
        pclk, n_pclk = phases(self.h, self.line, self.rendering)
        for drive in self.drive:
            extra = (extra or {}) | drive(self.line, self.h)
        pclk |= extra or {}
        n_pclk |= extra or {}
        for drive in self.drive_phases:
            during_pclk, during_n_pclk = drive(self.line, self.h)
            pclk |= during_pclk
            n_pclk |= during_n_pclk
        await self.clock.dot(pclk=self._filter(pclk), n_pclk=self._filter(n_pclk))
        for watch in self.watch:
            watch(self.line, self.h)
        self.h += 1
        if self.h == DOTS_PER_LINE:
            self.h = 0
            self.line = (self.line + 1) % LINES_PER_FRAME

    async def dots(self, count: int, extra: Signals | None = None):
        for _ in range(count):
            await self.dot(extra)

    async def run_to(self, line: int, h: int = 0):
        """Run until dot `h` of `line` is next."""
        while (self.line, self.h) != (line, h):
            await self.dot()

    async def write(self, strobe: str, value: int):
        """A CPU write: the strobe for two dots, then four dots without it.
        The data bus keeps the value afterwards, as the internal bus does."""
        self.dut.bus_DB_in.value = value
        await self.dots(2, {strobe: 1})
        await self.dots(4)

    async def read(self, strobe: str) -> int:
        """A CPU read: the strobe for two dots. Returns the data bus driver's
        value at the end of the second."""
        value: list[int] = []

        def capture(phase: str, _: int):
            if phase == "n_pclk":
                value.append(int(self.dut.bus_DB_out.value))

        await self.dot({strobe: 1})
        self.clock.monitors.append(capture)
        await self.dot({strobe: 1})
        self.clock.monitors.remove(capture)
        await self.dots(4)
        return value[-1]
