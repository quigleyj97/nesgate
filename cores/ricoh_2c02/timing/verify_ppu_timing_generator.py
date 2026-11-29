"""Directed tests for the timing generator (`ppu_timing_generator`), driving
its decoder rows by hand.

`verify_frame_timing.py` checks its outputs over whole frames, with the real
counters and decoder. This testbench checks the parts of it that are easier
to see one at a time: how long each row takes to reach its output, the
counter clears, and the frame-by-frame skip.
"""

from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from ppu_timing_generator import PpuTimingGenerator as DUT


async def setup(dut: "DUT") -> PixelClock:
    clock = PixelClock(dut)
    dut.reset_RES.value = 1
    dut.h_in.value = 0
    dut.v_in.value = 0
    dut.h_rows_HPLA.value = 0
    dut.v_rows_VPLA.value = 0
    dut.clip_objects_OBCLIP.value = 0
    dut.clip_background_BGCLIP.value = 0
    dut.black_BLACK.value = 0
    await clock.start()
    await clock.run(3)
    dut.reset_RES.value = 0
    await clock.run(2)
    return clock


def rows(*indices: int) -> int:
    return sum(1 << i for i in indices)


async def high_dots(dut: "DUT", clock: PixelClock, output: str, h_rows: int, dots: int = 4) -> list[tuple[int, str]]:
    """Drive `h_rows` for one dot, then run `dots` more. Returns the phases
    (dot, phase), counting from the driven dot as 0, in which `output` was
    high at the end."""
    seen: list[tuple[int, str]] = []
    start = clock.dots

    def monitor(phase: str, dot: int):
        if getattr(dut, output).value == 1:
            seen.append((dot - start, phase))

    clock.monitors.append(monitor)
    dut.h_rows_HPLA.value = h_rows
    await clock.dot()
    dut.h_rows_HPLA.value = 0
    await clock.run(dots)
    clock.monitors.remove(monitor)
    return seen


#: The double-latched outputs, and the rows that make them
DELAYED = {
    "start_evaluation_S_EV": rows(2),
    "clear_hpos_Z_HPOS": rows(5),
    "end_evaluation_E_EV": rows(7),
    "init_oam2_I_OAM2": rows(8),
    "object_read_OBJ_READ": rows(9),
    "visible_VIS": rows(10),
    "fetch_name_table_F_NT": rows(11),
    "fetch_region_FO": rows(15),
    "fetch_tile_a_F_TA": rows(13, 15),
    "fetch_tile_b_F_TB": rows(12, 14),
}


@cocotb.test()
async def test_rows_latched_twice(dut: "DUT"):
    """Each double-latched output is high for exactly the dot after its row:
    the row is latched during `/PCLK` and passed on during the next PCLK."""
    clock = await setup(dut)
    for output, h_rows in DELAYED.items():
        seen = await high_dots(dut, clock, output, h_rows)
        assert seen == [(1, "pclk"), (1, "n_pclk")], f"{output}: {seen}"


@cocotb.test()
async def test_evaluation_boundaries(dut: "DUT"):
    """`EVAL` is high for the dot after any of rows 5, 6 and 7 (dots 339,
    63 and 255)."""
    clock = await setup(dut)
    for row in (5, 6, 7):
        seen = await high_dots(dut, clock, "evaluation_EVAL", rows(row))
        assert seen == [(1, "pclk"), (1, "n_pclk")], f"Row {row}: {seen}"


@cocotb.test()
async def test_fetches_only_in_fetch_region(dut: "DUT"):
    """The tile fetch rows only reach their outputs in the background fetch
    region (rows 14 and 15)."""
    clock = await setup(dut)
    for output, row in (("fetch_tile_a_F_TA", 13), ("fetch_tile_b_F_TB", 12), ("fetch_attribute_F_AT", 16)):
        assert await high_dots(dut, clock, output, rows(row)) == [], output


@cocotb.test()
async def test_attribute_latched_once(dut: "DUT"):
    """`F_AT` is latched only once, during `/PCLK`, so it's high from its row's
    `/PCLK` through the next dot's PCLK, half a dot ahead of the others."""
    clock = await setup(dut)
    seen = await high_dots(dut, clock, "fetch_attribute_F_AT", rows(16, 15))
    assert seen == [(0, "n_pclk"), (1, "pclk")], seen


@cocotb.test()
async def test_counter_clears(dut: "DUT"):
    """Row 23 (dot 340) clears the H counter on the next dot, and steps the V
    counter. On the last line (V row 2), it clears the V counter too."""
    clock = await setup(dut)
    seen = await high_dots(dut, clock, "h_clear_HC", rows(23))
    assert seen == [(0, "n_pclk"), (1, "pclk")], seen
    dut.h_rows_HPLA.value = rows(23)
    await clock.dot()
    assert dut.v_step_V_IN.value == 1
    assert dut.v_clear_VC.value == 0
    dut.v_rows_VPLA.value = rows(2)
    await clock.dot()
    assert dut.h_clear_HC.value == 1
    assert dut.v_clear_VC.value == 1
    dut.h_rows_HPLA.value = 0
    dut.v_rows_VPLA.value = 0
    await clock.dot()
    assert dut.v_clear_VC.value == 0


async def frame(dut: "DUT", clock: PixelClock) -> bool:
    """Run a frame's worth of even/odd inputs: V8 high for lines 256-261,
    then the pre-render line's dot 339 (row 5) with RESCL high. Returns
    whether dot 339 cleared the H counter."""
    dut.v_in.value = 256
    await clock.run(2)
    dut.v_rows_VPLA.value = rows(8)
    await clock.run(2)
    dut.h_rows_HPLA.value = rows(5)
    await clock.dot()
    skipped = dut.h_clear_HC.value == 1
    dut.h_rows_HPLA.value = 0
    dut.v_rows_VPLA.value = 0
    dut.v_in.value = 0
    await clock.run(2)
    return skipped


@cocotb.test()
async def test_every_other_frame_skips(dut: "DUT"):
    """Dot 339 of the pre-render line clears the H counter on every other
    frame, starting with the second after reset."""
    clock = await setup(dut)
    skips = [await frame(dut, clock) for _ in range(6)]
    assert skips == [False, True] * 3


@cocotb.test()
async def test_skip_needs_rescl(dut: "DUT"):
    """Row 5 alone (dot 339 of other lines) never clears the H counter."""
    clock = await setup(dut)
    for _ in range(4):
        dut.v_in.value = 256
        await clock.run(2)
        dut.v_in.value = 0
        dut.h_rows_HPLA.value = rows(5)
        await clock.dot()
        assert dut.h_clear_HC.value == 0
        dut.h_rows_HPLA.value = 0
        await clock.run(2)


@cocotb.test()
async def test_scroll_copy_and_black(dut: "DUT"):
    """`SC_CNT` follows the HBlank flip-flop (set by row 19, reset by row 20),
    unless rendering is disabled. BLNK is high whenever BLACK is."""
    clock = await setup(dut)
    await clock.dot(n_pclk={"h_rows_HPLA": rows(19)})
    await clock.run(3)
    assert dut.scroll_copy_SC_CNT.value == 1
    dut.black_BLACK.value = 1
    await clock.dot()
    assert dut.scroll_copy_SC_CNT.value == 0
    assert dut.blank_BLNK.value == 1
    dut.black_BLACK.value = 0
    await clock.dot(n_pclk={"h_rows_HPLA": rows(20)})
    await clock.dot()
    assert dut.scroll_copy_SC_CNT.value == 0
