"""Tests for the tile counters (`tile_counters`), NESdev's `v`.

Checked against NESdev's PPU scrolling page: the copy of `t` after the second
`$PPUADDR` write, the `$PPUDATA` increments, and while rendering, coarse X stepping
every 8 dots, Y stepping at dot 256 (wrapping coarse Y at 29 and 31), the
horizontal copy at dot 257 and the vertical copy on dots 280-304 of the
pre-render line. Values are read during the PCLK phase of a dot, so a step at
the end of dot 8 shows from dot 9.
"""

from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.data_reader.fetch_timing import FetchDriver
from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from tile_counters import TileCounters as DUT

PORTS = {
    "H0_DD": "h0_delayed_H0_DD",
    "F_TB": "fetch_tile_b_F_TB",
    "E_EV": "end_evaluation_E_EV",
    "SC_CNT": "scroll_counters_SC_CNT",
    "BLNK": "blank_BLNK",
}


def read_v(dut: "DUT") -> int:
    nt = int(dut.name_table_address_NT_ADR.value)
    return (
        int(dut.tile_h_THO.value)
        | int(dut.tile_v_TVO.value) << 5
        | ((nt >> 10) & 3) << 10
        | int(dut.fine_v_FVO.value) << 12
    )


def set_t(dut: "DUT", t: int):
    dut.tile_h_TH.value = t & 0x1F
    dut.tile_v_TV.value = (t >> 5) & 0x1F
    dut.name_table_h_NTH.value = (t >> 10) & 1
    dut.name_table_v_NTV.value = (t >> 11) & 1
    dut.fine_v_FV.value = (t >> 12) & 7


async def setup(dut: "DUT") -> FetchDriver:
    clock = PixelClock(dut)
    for name in (
        "write_W6_2", "scroll_counters_SC_CNT", "vblank_clear_RESCL", "end_evaluation_E_EV",
        "tile_step_TSTEP", "fetch_tile_b_F_TB", "h0_delayed_H0_DD", "increment_32_I_1_32",
    ):
        getattr(dut, name).value = 0
    dut.blank_BLNK.value = 1
    set_t(dut, 0)
    await clock.start()
    driver = FetchDriver(dut, clock, PORTS)
    driver.rendering = False
    await driver.dot()
    return driver


async def load_v(driver: FetchDriver, v: int):
    """Copy `v` in through `t` and the second `$PPUADDR` write, while
    blanking."""
    rendering = driver.rendering
    driver.rendering = False
    set_t(driver.dut, v)
    await driver.dot(pclk={"write_W6_2": 1}, n_pclk={"write_W6_2": 1})
    for _ in range(3):
        await driver.dot()
    driver.rendering = rendering


async def step(driver: FetchDriver):
    """A `$PPUDATA` access's TSTEP, as the VRAM controller makes it: through a
    dot's `/PCLK`."""
    await driver.dot(pclk={"tile_step_TSTEP": 1}, n_pclk={"tile_step_TSTEP": 1})
    await driver.dot()


async def trace(driver: FetchDriver, dots: int) -> list[int]:
    """`v` during the PCLK of each of the next `dots` dots."""
    seen: list[int] = []

    def monitor(phase: str, _: int):
        if phase == "pclk":
            seen.append(read_v(driver.dut))

    driver.clock.monitors.append(monitor)
    for _ in range(dots):
        await driver.dot()
    driver.clock.monitors.remove(monitor)
    return seen


@cocotb.test()
async def test_second_2006_write_copies_t(dut: "DUT"):
    """The second `$PPUADDR` write copies all of `t` into `v`, 1 to 1.5 dots after
    the write ends, and not before."""
    driver = await setup(dut)
    set_t(dut, 0x7FFF)
    await driver.dot(pclk={"write_W6_2": 1}, n_pclk={"write_W6_2": 1})
    await driver.dot(pclk={"write_W6_2": 1})
    assert read_v(dut) == 0, "Copied before the write ended"
    await driver.dot()
    assert read_v(dut) == 0x7FFF, "Not copied a dot and a half after the write"
    set_t(dut, 0x1234)
    await driver.line()
    assert read_v(dut) == 0x7FFF, "Copied again without a write"
    await load_v(driver, 0x2ABC)
    assert read_v(dut) == 0x2ABC


@cocotb.test()
async def test_increments_while_blanking(dut: "DUT"):
    """While blanking, a `$PPUDATA` access steps `v` by 1, or by 32 with `$PPUCTRL`
    bit 2 set, as one 15-bit counter."""
    driver = await setup(dut)
    for start, increment_32 in ((0x0000, 0), (0x001F, 0), (0x03FF, 0), (0x0FFF, 0), (0x7FFF, 0),
                                (0x0000, 1), (0x03E0, 1), (0x2FE5, 1), (0x7FE0, 1)):
        dut.increment_32_I_1_32.value = increment_32
        await load_v(driver, start)
        for count in range(1, 4):
            await step(driver)
            expected = (start + count * (32 if increment_32 else 1)) & 0x7FFF
            assert read_v(dut) == expected, f"{start:04X} + {count} steps (32: {increment_32})"


@cocotb.test()
async def test_address_while_blanking(dut: "DUT"):
    """While blanking, the name table address is `v` itself (14 bits)."""
    driver = await setup(dut)
    for v in (0x3F00, 0x2400, 0x7FFF, 0x0123):
        await load_v(driver, v)
        assert dut.name_table_address_NT_ADR.value == v & 0x3FFF


async def load_v_at(driver: FetchDriver, v: int, h: int):
    """Load `v` while blanking, then run up to dot `h` and start rendering."""
    driver.rendering = False
    await driver.run_to((h - 4) % 341)
    await load_v(driver, v)
    driver.rendering = True


@cocotb.test()
async def test_coarse_x_while_rendering(dut: "DUT"):
    """While rendering, coarse X steps at the end of dots 8, 16, ... 256, 328
    and 336, wrapping from 31 to 0 into the other horizontal name table, and
    dot 257 copies the horizontal bits of `t`."""
    driver = await setup(dut)
    await load_v_at(driver, 0x001E, 0)
    set_t(dut, 0x0401 | 0x7BE0)
    seen = await trace(driver, 341)
    coarse_x = 0x1E
    for dot in range(341):
        if dot in range(9, 258, 8):
            coarse_x += 1
            if coarse_x == 32:
                coarse_x = 0x400
        if dot == 258:
            coarse_x = 0x401
        if dot in (329, 337):
            coarse_x += 1
        assert seen[dot] & 0x41F == coarse_x, f"Dot {dot}: v {seen[dot]:04X}"


@cocotb.test()
async def test_y_while_rendering(dut: "DUT"):
    """While rendering, fine Y steps at the end of dot 256, carrying into
    coarse Y, which wraps from 29 to 0 into the other vertical name table,
    and from 31 to 0 without."""
    driver = await setup(dut)
    for start, after in ((0x0000, 0x1000), (0x6000, 0x7000), (0x7000, 0x0020), (0x73A0, 0x0800),
                         (0x7BA0, 0x0000), (0x73E0, 0x0000), (0x7BE0, 0x0800), (0x7340, 0x0360)):
        await load_v_at(driver, start, 0)
        seen = await trace(driver, 260)
        assert seen[256] & 0x7BE0 == start, f"{start:04X} stepped before dot 256"
        assert seen[257] & 0x7BE0 == after, f"{start:04X} stepped to {seen[257]:04X}"
        # The copy at dot 257 doesn't touch the vertical bits
        assert seen[259] & 0x7BE0 == after, f"{start:04X} changed again at 257"


@cocotb.test()
async def test_vertical_copy_on_pre_render_line(dut: "DUT"):
    """On the pre-render line, dots 280-304 copy the vertical bits of `t`, and
    no other line does."""
    driver = await setup(dut)
    await load_v_at(driver, 0x0000, 260)
    set_t(dut, 0x7BE0)
    seen = await trace(driver, 60)
    assert all(v & 0x7BE0 != 0x7BE0 for v in seen), "Copied off the pre-render line"

    dut.vblank_clear_RESCL.value = 1
    await driver.run_to(270)
    vertical: dict[int, int] = {}
    for dot in range(270, 320):
        # Change `t` during the copies: the last one, at dot 304, sticks
        set_t(dut, 0x7BE0 if dot < 300 else 0x5280 if dot <= 304 else 0x0000)
        await driver.dot()
        vertical[dot] = read_v(dut) & 0x7BE0
    assert vertical[279] != 0x7BE0, "Copied before dot 280"
    assert vertical[280] == 0x7BE0, "Didn't copy at dot 280"
    assert all(vertical[dot] == 0x5280 for dot in range(304, 320)), "Copy didn't stop at 304"


@cocotb.test()
async def test_fetch_addresses(dut: "DUT"):
    """While rendering, the name table address is `$PPUCTRL | (v & $0FFF)`, and
    the attribute address `$23C0 | (v & $0C00) | ((v >> 4) & $38) |
    ((v >> 2) & $07)`."""
    driver = await setup(dut)
    for v in (0x0000, 0x7FFF, 0x2D6B, 0x5294, 0x0C3A):
        await load_v(driver, v)
        dut.blank_BLNK.value = 0
        await driver.clock.dot(pclk={"blank_BLNK": 0}, n_pclk={"blank_BLNK": 0})
        assert dut.name_table_address_NT_ADR.value == 0x2000 | (v & 0x0FFF), f"NT for {v:04X}"
        attribute = 0x23C0 | (v & 0x0C00) | ((v >> 4) & 0x38) | ((v >> 2) & 0x07)
        assert dut.attribute_address_AT_ADR.value == attribute, f"AT for {v:04X}"
        dut.blank_BLNK.value = 1


@cocotb.test()
async def test_2007_while_rendering(dut: "DUT"):
    """A `$PPUDATA` access while rendering steps both coarse X and Y, with their
    rendering wraps, whatever `$PPUCTRL` bit 2 says."""
    driver = await setup(dut)
    dut.increment_32_I_1_32.value = 1
    for start, after in ((0x0000, 0x1001), (0x701F, 0x0420), (0x73BF, 0x0C00)):
        await load_v_at(driver, start, 262)
        await step(driver)
        assert read_v(dut) == after, f"{start:04X} stepped to {read_v(dut):04X}"
