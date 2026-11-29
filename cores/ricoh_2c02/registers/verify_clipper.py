"""Tests for the clipper (`clipper`), against NESdev's PPUMASK (`$PPUMASK`)
description: the background and the sprites are each drawn only where
they're enabled (bits 3 and 4), on the visible dots, and not in the left 8
pixels while clipping is on (bits 1 and 2 clear).

The inputs are latched during `/PCLK`, so each dot's outputs follow the
inputs as they were during its `/PCLK`.
"""

from itertools import product
from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from clipper import Clipper as DUT


async def setup(dut: "DUT") -> PixelClock:
    clock = PixelClock(dut)
    dut.visible_VIS.value = 0
    dut.clip_background_CLIP_B.value = 0
    dut.clip_objects_CLIP_O.value = 0
    dut.background_enable_BGE.value = 0
    dut.objects_enable_OBE.value = 0
    await clock.start()
    await clock.run(2)
    return clock


@cocotb.test()
async def test_every_combination(dut: "DUT"):
    """Each layer is hidden unless it's enabled, the dot is visible, and it
    isn't clipped."""
    clock = await setup(dut)
    for visible, clip, enable in product((0, 1), repeat=3):
        dut.visible_VIS.value = visible
        dut.clip_background_CLIP_B.value = clip
        dut.clip_objects_CLIP_O.value = clip
        dut.background_enable_BGE.value = enable
        dut.objects_enable_OBE.value = enable
        await clock.dot()
        hidden = int(not (visible and enable and not clip))
        assert dut.clip_background_CLPB.value == hidden, (visible, clip, enable)
        assert dut.clip_objects_CLPO.value == hidden, (visible, clip, enable)


@cocotb.test()
async def test_layers_are_separate(dut: "DUT"):
    """The background's and the sprites' controls are independent."""
    clock = await setup(dut)
    dut.visible_VIS.value = 1
    dut.background_enable_BGE.value = 1
    dut.objects_enable_OBE.value = 1
    dut.clip_objects_CLIP_O.value = 1
    await clock.dot()
    assert (dut.clip_background_CLPB.value, dut.clip_objects_CLPO.value) == (0, 1)
    dut.clip_objects_CLIP_O.value = 0
    dut.clip_background_CLIP_B.value = 1
    await clock.dot()
    assert (dut.clip_background_CLPB.value, dut.clip_objects_CLPO.value) == (1, 0)
    dut.clip_background_CLIP_B.value = 0
    dut.objects_enable_OBE.value = 0
    await clock.dot()
    assert (dut.clip_background_CLPB.value, dut.clip_objects_CLPO.value) == (0, 1)


@cocotb.test()
async def test_latched_during_n_pclk(dut: "DUT"):
    """Changes during PCLK only show once `/PCLK` has latched them, and then
    hold through the next PCLK."""
    clock = await setup(dut)
    dut.background_enable_BGE.value = 1
    dut.objects_enable_OBE.value = 1
    seen: list[tuple[str, int, int]] = []
    clock.monitors.append(
        lambda phase, _: seen.append((phase, int(dut.clip_background_CLPB.value), int(dut.clip_objects_CLPO.value)))
    )
    # Visible only during a PCLK phase: never latched
    await clock.dot(pclk={"visible_VIS": 1})
    await clock.dot()
    assert all(s[1:] == (1, 1) for s in seen), seen
    seen.clear()
    # Visible during a /PCLK phase: shown from then to the end of the next
    # PCLK
    await clock.dot(n_pclk={"visible_VIS": 1})
    await clock.run(2)
    assert seen == [("pclk", 1, 1), ("n_pclk", 0, 0), ("pclk", 0, 0), ("n_pclk", 1, 1), ("pclk", 1, 1), ("n_pclk", 1, 1)]
