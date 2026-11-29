"""The timing generator's outputs that the data reader and the VRAM
controller act on, worked out dot by dot for their testbenches.

Each output is a row of the H decoder, delayed by the timing generator's
latches:

- One latch, open during `/PCLK` (`H0'`, `H1'`, `H2'`, `F_AT`, `SC_CNT`):
  latched from the H counter during a dot's `/PCLK`, so it holds from there
  through the next dot's PCLK.
- Two latches, the second open during PCLK (`H0''`, `F_NT`, `F_TA`, `F_TB`,
  `FO`, `E_EV`, `OBJ_READ`): the value for the previous dot, through the
  whole dot.

So during dot `h`, the PCLK phase sees both kinds for dot `h - 1`, and the
`/PCLK` phase sees two-latch signals for `h - 1` and one-latch signals for
`h`. With the row ranges from the H decoder, that puts the background fetches
where NESdev documents them: name table on dots 1-2 of every 8, attribute on
3-4, pattern low on 5-6 and high on 7-8, with coarse X stepping at the end of
dot 8.
"""

from typing import Any

from cores.ricoh_2c02.ppu_clock import PixelClock

#: Dots in a scanline
DOTS = 341


def _fetch_region(h: int) -> bool:
    return h <= 255 or 320 <= h <= 335


def one_latch(h: int, rendering: bool) -> dict[str, int]:
    """The one-latch signals while the H counter is `h`."""
    return {
        "H0_D": h & 1,
        "H1_D": (h >> 1) & 1,
        "H2_D": (h >> 2) & 1,
        "F_AT": int(rendering and _fetch_region(h) and h % 8 in (2, 3)),
        "SC_CNT": int(rendering and 279 <= h <= 303),
    }


def two_latch(h: int, rendering: bool) -> dict[str, int]:
    """The two-latch signals for the dot after the H counter was `h`."""
    fetch = rendering and _fetch_region(h)
    return {
        "H0_DD": h & 1,
        "F_NT": int(rendering and h % 8 in (0, 1)),
        "F_TA": int(fetch and h % 8 in (4, 5)),
        "F_TB": int(fetch and h % 8 in (6, 7)),
        "FO": int(fetch),
        "E_EV": int(rendering and h == 255),
        "OBJ_READ": int(rendering and 256 <= h <= 319),
    }


class FetchDriver:
    """Runs an entity dot by dot, driving whichever timing signals it has.

    `ports` maps the signal names above to the entity's port names.
    `rendering` stands in for BLNK being low; BLNK itself, if mapped, is
    driven too.
    """

    def __init__(self, dut: Any, clock: PixelClock, ports: dict[str, str]):
        self.dut = dut
        self.clock = clock
        self.ports = ports
        self.rendering = True
        #: The H counter during the dot about to run
        self.h = 0

    def _map(self, signals: dict[str, int]) -> dict[str, int]:
        return {self.ports[name]: value for name, value in signals.items() if name in self.ports}

    async def dot(self, pclk: dict[str, int] | None = None, n_pclk: dict[str, int] | None = None):
        """Run the dot for the current H, setting `pclk` and `n_pclk` on top
        of the timing signals (as port names)."""
        previous = (self.h - 1) % DOTS
        delayed = two_latch(previous, self.rendering)
        blank = {"BLNK": int(not self.rendering)}
        first = self._map(one_latch(previous, self.rendering) | delayed | blank) | (pclk or {})
        second = self._map(one_latch(self.h, self.rendering) | delayed | blank) | (n_pclk or {})
        await self.clock.dot(pclk=first, n_pclk=second)
        self.h = (self.h + 1) % DOTS

    async def run_to(self, h: int):
        """Run dots until the H counter is about to be `h`."""
        while self.h != h:
            await self.dot()

    async def line(self):
        """Run one whole scanline, from where the H counter is."""
        for _ in range(DOTS):
            await self.dot()
