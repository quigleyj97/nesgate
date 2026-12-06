"""Tests for the whole console (`console`): the motherboard with the NROM
board plugged in.

The motherboard's own testbench covers the board. These check that the NROM
cartridge is wired into it: programs run from its PRG ROM (mirrored on
NROM-128), and the PPU reads its CHR ROM and sees the mirroring its pad
sets. The `GENERIC_*` variables say which board this is.
"""

import os
from typing import TYPE_CHECKING

import cocotb

from cores.console.harness import (
    NMI_VECTOR,
    RESET_VECTOR,
    RESULTS,
    Assembler,
    ConsoleHarness,
)
from cores.console.programs import CHR_BYTE, ppu_program, ppu_results

if TYPE_CHECKING:
    from console import Console as DUT

NROM_256 = os.getenv("GENERIC_nrom_256", "true") == "true"
MIRRORING = "horizontal" if os.getenv("GENERIC_horizontal_mirroring", "false") == "true" else "vertical"


async def boot(dut: "DUT", code: Assembler) -> ConsoleHarness:
    harness = ConsoleHarness(dut)
    harness.cartridge.load(code.origin, code.assemble())
    harness.cartridge.set_vector(RESET_VECTOR, code.labels["reset"])
    harness.cartridge.set_vector(NMI_VECTOR, code.labels.get("nmi", code.labels["reset"]))
    harness.cartridge.chr[0x0123] = CHR_BYTE
    await harness.start()
    return harness


@cocotb.test()
async def test_prg_rom(dut: "DUT"):
    """The CPU runs from PRG ROM. NROM-256's second 16 KiB is at $C000;
    NROM-128 has only one, which appears at both $8000 and $C000."""
    code = Assembler(0x8000).label("reset")
    code.lda(0xB000).sta(RESULTS).lda(0xF000).sta(RESULTS)
    code.label("done").jmp("done")
    harness = ConsoleHarness(dut)
    harness.cartridge.load(0xB000, [0x11])
    harness.cartridge.load(0xF000, [0x22])
    harness.cartridge.load(code.origin, code.assemble())
    harness.cartridge.set_vector(RESET_VECTOR, code.labels["reset"])
    await harness.start()
    assert await harness.run_until_results(2) == [0x11, 0x22 if NROM_256 else 0x11]


@cocotb.test()
async def test_ppu(dut: "DUT"):
    """The PPU reads CHR from the cartridge's CHR ROM, and the nametables
    mirror as the cartridge's pad says. The PPU's NMI reaches the CPU."""
    harness = await boot(dut, ppu_program())
    assert await harness.run_until_results(4, max_cycles=150_000) == ppu_results(MIRRORING)
