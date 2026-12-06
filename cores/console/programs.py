"""Test programs shared by the motherboard's and the console's testbenches.

Each starts at the `reset` label, and writes its results to `RESULTS`.
"""

from cores.console.harness import RESULTS, Assembler

PPUCTRL = 0x2000
PPUSTATUS = 0x2002
PPUADDR = 0x2006
PPUDATA = 0x2007

#: The byte the PPU programs expect at CHR $0123
CHR_BYTE = 0x5A


def controller_program() -> Assembler:
    """Strobe the controllers, then read $4016 ten times and $4017 ten
    times."""
    code = Assembler(0x8000).label("reset")
    code.lda_imm(1).sta(0x4016).lda_imm(0).sta(0x4016)
    for register in (0x4016, 0x4017):
        loop = f"read_{register:04X}"
        code.ldx_imm(10).label(loop).lda(register).sta(RESULTS).emit(0xCA).bne(loop)  # DEX
    code.label("done").jmp("done")
    return code


def ppu_program() -> Assembler:
    """Wait for the PPU to warm up (two VBlanks, so the pre-render line has
    cleared its reset), then write $AB to $2000 and $CD to $2C00, read
    $2400, $2800 and CHR $0123 back through $PPUDATA, and turn on the NMI,
    whose handler writes $99."""
    code = Assembler(0x8000).label("reset")
    code.emit(0x78)  # SEI
    code.ldx_imm(0xFF).emit(0x9A)  # TXS
    for wait in ("vblank_1", "vblank_2"):
        code.label(wait).bit(PPUSTATUS).bpl(wait)

    def point(address: int):
        code.lda_imm(address >> 8).sta(PPUADDR).lda_imm(address & 0xFF).sta(PPUADDR)

    point(0x2000)
    code.lda_imm(0xAB).sta(PPUDATA)
    point(0x2C00)
    code.lda_imm(0xCD).sta(PPUDATA)
    for address in (0x2400, 0x2800, 0x0123):
        point(address)
        # The first read only fills the read buffer
        code.lda(PPUDATA).lda(PPUDATA).sta(RESULTS)
    code.lda_imm(0x80).sta(PPUCTRL)
    code.label("done").jmp("done")
    code.label("nmi").lda_imm(0x99).sta(RESULTS).emit(0x40)  # RTI
    return code


def ppu_results(mirroring: str) -> list[int]:
    """What `ppu_program` reports: $2400, $2800, CHR $0123, then the NMI."""
    if mirroring == "vertical":
        return [0xCD, 0xAB, CHR_BYTE, 0x99]
    return [0xAB, 0xCD, CHR_BYTE, 0x99]


PPUMASK = 0x2001
OAMADDR = 0x2003
PPUSCROLL = 0x2005
OAMDMA = 0x4014

#: Where `render_program` keeps its data in PRG ROM
NAMETABLE_DATA = 0xC000
OAM_DATA = 0xC800
PALETTE_DATA = 0xC900


def render_program(ctrl: int, mask: int, scroll: tuple[int, int]) -> Assembler:
    """Fill both nametables ($2000-$27FF) from `NAMETABLE_DATA`, the palette
    from `PALETTE_DATA`, and OAM from `OAM_DATA` (copied to $0200, then by
    sprite DMA), with rendering off. Then, in the next VBlank, set $PPUCTRL,
    the scroll and $PPUMASK, and write $01 to `RESULTS`: the next frame is
    drawn from those."""
    code = Assembler(0x8000).label("reset")
    code.emit(0x78)  # SEI
    code.ldx_imm(0xFF).emit(0x9A)  # TXS
    for wait in ("vblank_1", "vblank_2"):
        code.label(wait).bit(PPUSTATUS).bpl(wait)

    def copy(source: int, destination: int, count: int, indexed_destination: bool, name: str):
        code.ldx_imm(0x100 - count).label(name).lda_x(source - (0x100 - count))
        if indexed_destination:
            code.sta_x(destination - (0x100 - count))
        else:
            code.sta(destination)
        code.inx().bne(name)

    code.lda_imm(0x20).sta(PPUADDR).lda_imm(0x00).sta(PPUADDR)
    for page in range(8):
        copy(NAMETABLE_DATA + page * 0x100, PPUDATA, 0x100, False, f"nametable_{page}")
    code.lda_imm(0x3F).sta(PPUADDR).lda_imm(0x00).sta(PPUADDR)
    copy(PALETTE_DATA, PPUDATA, 0x20, False, "palette")
    copy(OAM_DATA, 0x0200, 0x100, True, "oam")
    code.lda_imm(0x00).sta(OAMADDR).lda_imm(0x02).sta(OAMDMA)

    code.label("vblank_3").bit(PPUSTATUS).bpl("vblank_3")
    code.lda_imm(ctrl).sta(PPUCTRL)
    code.lda_imm(scroll[0]).sta(PPUSCROLL).lda_imm(scroll[1]).sta(PPUSCROLL)
    code.lda_imm(mask).sta(PPUMASK)
    code.lda_imm(0x01).sta(RESULTS)
    code.label("done").jmp("done")
    return code
