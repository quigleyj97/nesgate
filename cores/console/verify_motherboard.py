"""Tests for the NES motherboard (`motherboard`).

These run programs from an NROM cartridge modeled on the connector (see
`MotherboardHarness`), and check what they compute against the NES's
documented behaviour (NESdev): the work RAM and its mirrors, open bus, the
controller ports, the PPU's registers and VRAM, the PPU's NMI, and a
rendered frame, checked against the 2C02's reference renderer.
"""

import random
from typing import TYPE_CHECKING

import cocotb
from cocotb.triggers import RisingEdge, Timer

from cores.console.harness import (
    CLK_NS,
    NMI_VECTOR,
    RESET_VECTOR,
    RESULTS,
    Assembler,
    MotherboardHarness,
)
from cores.console.programs import (
    CHR_BYTE,
    NAMETABLE_DATA,
    OAM_DATA,
    PALETTE_DATA,
    controller_program,
    ppu_program,
    ppu_results,
    render_program,
)
from cores.ricoh_2c02.reference import render

if TYPE_CHECKING:
    from motherboard import Motherboard as DUT


async def boot(dut: "DUT", code: Assembler, mirroring: str = "vertical") -> MotherboardHarness:
    harness = MotherboardHarness(dut, mirroring)
    harness.cartridge.load(code.origin, code.assemble())
    harness.cartridge.set_vector(RESET_VECTOR, code.labels["reset"])
    harness.cartridge.set_vector(NMI_VECTOR, code.labels.get("nmi", code.labels["reset"]))
    await harness.start()
    return harness


@cocotb.test()
async def test_work_ram(dut: "DUT"):
    """The work RAM's 2 KiB fill $0000-$1FFF, mirrored four times."""
    code = Assembler(0x8000).label("reset")
    code.lda_imm(0x42).sta(0x0005).lda(0x0805).sta(RESULTS)
    code.lda_imm(0x17).sta(0x1FFF).lda(0x07FF).sta(RESULTS)
    code.lda(0x1005).sta(RESULTS)
    code.label("done").jmp("done")
    harness = await boot(dut, code)
    assert await harness.run_until_results(3) == [0x42, 0x17, 0x42]


@cocotb.test()
async def test_open_bus(dut: "DUT"):
    """Nothing answers $5000, so it reads what the bus last held: the high
    byte of the instruction's operand. The PPU's registers don't reach
    $4000, nor the work RAM $2000."""
    code = Assembler(0x8000).label("reset")
    code.lda(0x5000).sta(RESULTS)
    code.lda(0x5FFF).sta(RESULTS)
    code.label("done").jmp("done")
    harness = await boot(dut, code)
    assert await harness.run_until_results(2) == [0x50, 0x5F]


@cocotb.test()
async def test_controllers(dut: "DUT"):
    """Strobing $4016 latches both controllers, and each read of $4016 or
    $4017 returns the next button in D0, A first, then ones once all eight
    are out. D1-D4 read zero, and D5-D7 are open bus ($40, from the
    address)."""
    code = controller_program()
    harness = await boot(dut, code)
    harness.controller_1.buttons = 0b1010_0101
    harness.controller_2.buttons = 0b0001_1000
    results = await harness.run_until_results(20)
    expected_1 = [0x40 | (0b1010_0101 >> bit) & 1 for bit in range(8)] + [0x41, 0x41]
    expected_2 = [0x40 | (0b0001_1000 >> bit) & 1 for bit in range(8)] + [0x41, 0x41]
    assert results[:10] == expected_1, f"$4016 read {[f'{r:02X}' for r in results[:10]]}"
    assert results[10:] == expected_2, f"$4017 read {[f'{r:02X}' for r in results[10:]]}"


@cocotb.test()
async def test_ppu_vertical_mirroring(dut: "DUT"):
    """With the cartridge's CIRAM A10 on PA10, $2400 and $2C00 share a
    nametable, and $2000 and $2800 the other. CHR comes from the cartridge,
    and the PPU's VBlank NMI reaches the CPU."""
    harness = await boot(dut, ppu_program(), "vertical")
    harness.cartridge.chr[0x0123] = CHR_BYTE
    assert await harness.run_until_results(4, max_cycles=150_000) == ppu_results("vertical")


@cocotb.test()
async def test_ppu_horizontal_mirroring(dut: "DUT"):
    """With CIRAM A10 on PA11, $2000 and $2400 share a nametable, and $2800
    and $2C00 the other."""
    harness = await boot(dut, ppu_program(), "horizontal")
    harness.cartridge.chr[0x0123] = CHR_BYTE
    assert await harness.run_until_results(4, max_cycles=150_000) == ppu_results("horizontal")


# region Rendering

#: The colour of pixel x of a line comes out while the PPU's H counter is at
#: x + 4 (see the 2C02's `verify_ricoh_2c02.py`)
PIXEL_LATENCY = 4
PRE_RENDER_LINE = 261


def random_sprites(rng: random.Random) -> list[int]:
    """64 8x8 sprites, at most 8 on any line, anywhere on the screen."""
    oam: list[int] = []
    lines = [0] * 256
    for _ in range(64):
        y = rng.randrange(240)
        if max(lines[y + 1:y + 9], default=0) >= 8:
            y = 0xF0
        else:
            for line in range(y + 1, min(y + 9, 256)):
                lines[line] += 1
        oam += [y, rng.randrange(256), rng.randrange(256), rng.randrange(256)]
    return oam


async def capture_frame(dut: "DUT") -> list[list[int]]:
    """Record the PPU's `pixel_color` for every pixel of the next frame, from
    line 0, sampled as its pixel clock rises."""
    ppu = dut.ppu
    pixels = [[-1] * 256 for _ in range(240)]
    while int(ppu.v_counter.value) != PRE_RENDER_LINE:
        # Half a line (a line is 341 dots of four CLK cycles)
        await Timer(341 * 2 * CLK_NS, unit="ns")
    while True:
        await RisingEdge(ppu.pclk)
        line, dot = int(ppu.v_counter.value), int(ppu.h_counter.value)
        if line < 240 and PIXEL_LATENCY <= dot < 256 + PIXEL_LATENCY:
            pixels[line][dot - PIXEL_LATENCY] = int(ppu.pixel_color.value)
        if line == 240:
            return pixels


@cocotb.test()
async def test_render(dut: "DUT"):
    """A frame of scrolled background and sprites, rendered from the board's
    nametable RAM and the cartridge's CHR, every pixel as NESdev's rendering
    rules say (the 2C02's `reference.py`). The motherboard's VRAM path
    answers a metaclock or two late (the address latch and the RAM are both
    sampled on the metaclock), and this checks the PPU still gets every byte
    in time at one metaclock per `CLK` half-cycle."""
    rng = random.Random(40)
    ctrl, mask, scroll = 0x11, 0x1E, (77, 133)
    nametables = bytes(rng.randrange(256) for _ in range(0x800))
    oam = random_sprites(rng)
    palette = [rng.randrange(64) for _ in range(32)]
    code = render_program(ctrl, mask, scroll)
    harness = MotherboardHarness(dut, "vertical")
    harness.cartridge.chr[:] = bytes(rng.randrange(256) for _ in range(0x2000))
    harness.cartridge.load(NAMETABLE_DATA, nametables)
    harness.cartridge.load(OAM_DATA, oam)
    harness.cartridge.load(PALETTE_DATA, palette)
    harness.cartridge.load(code.origin, code.assemble())
    harness.cartridge.set_vector(RESET_VECTOR, code.labels["reset"])
    await harness.start()
    await harness.run_until_results(1, max_cycles=200_000)
    pixels = await capture_frame(dut)

    def peek(address: int) -> int:
        if address < 0x2000:
            return harness.cartridge.chr[address]
        # Vertical mirroring: $2000 and $2800 are the first 1 KiB
        return nametables[(address & 0x400) | (address & 0x3FF)]

    palette_ram = list(palette)
    for mirror in (0x10, 0x14, 0x18, 0x1C):
        palette_ram[mirror & 0x0F] = palette[mirror]
    x, y = scroll
    t = (ctrl & 3) << 10 | (y >> 3) << 5 | x >> 3 | (y & 7) << 12
    stored_oam = bytes(b & 0xE3 if n % 4 == 2 else b for n, b in enumerate(oam))
    reference = render(peek, bytes(palette_ram), stored_oam, ctrl, mask, t, x & 7)
    wrong = [
        (px, py, pixels[py][px], reference.pixels[py][px])
        for py in range(240) for px in range(256)
        if pixels[py][px] != reference.pixels[py][px]
    ]
    assert not wrong, (
        f"{len(wrong)} pixels wrong, first: "
        + ", ".join(f"({px},{py}) {got:#04x} != {want:#04x}" for px, py, got, want in wrong[:8])
    )

# endregion
