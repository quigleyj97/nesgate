"""Convert an iNES or NES 2.0 ROM image (`.nes`) into a VHDL package,
`cartridge_rom`, for a synthesis top level to build a cartridge from.

The package has:

- `rom_t`, an array of bytes
- `PRG_ROM` and `CHR_ROM`, the ROMs' contents (8 KiB of zeros for `CHR_ROM`
  if the cartridge has CHR RAM)
- `MAPPER`, and each of the board's options, as the `console` entity's
  generics take them: `NROM_256`, `HORIZONTAL_MIRRORING`, `PRG_RAM_SIZE`,
  `CHR_RAM`, `PRG_ROM_512K` and `PRG_UNBANKED`

Only what the console core models is accepted:

- Mapper 0 (NROM): 16 or 32 KiB of PRG ROM, and 8 KiB of CHR ROM (not CHR
  RAM).
- Mapper 1 (SxROM, with the MMC1): up to 256 KiB of PRG ROM and 128 KiB of
  CHR ROM, or up to 512 KiB of PRG ROM with 8 KiB of CHR RAM. The PRG RAM is
  what the header says: 0, 8, 16 or 32 KiB. An iNES header that says zero
  means 8 KiB, so SOROM, SXROM and SZROM games (with 16 or 32 KiB) need a
  header that gives their size, ideally NES 2.0.

Usage: python -m util.ines_to_vhdl <rom.nes> <output.vhdl>

If the ROM file doesn't exist, it writes a blank cartridge instead (every
PRG byte `$EA`, so the CPU runs NOPs, and blank CHR) and warns, so the
design still builds without a ROM, as in CI.
"""

import sys
from dataclasses import dataclass
from pathlib import Path

PRG_BANK = 0x4000
CHR_BANK = 0x2000
HEADER_SIZE = 16
TRAINER_SIZE = 512
#: The PRG ROM size that needs an outer bank line, on SUROM and SXROM
PRG_ROM_512K = 0x80000


class RomError(Exception):
    pass


@dataclass
class Cartridge:
    mapper: int
    prg: bytes
    chr: bytes
    #: NROM's mirroring pad
    horizontal_mirroring: bool = False
    #: SxROM's options, as the `sxrom` entity's generics
    prg_ram_size: int = 0
    chr_ram: bool = False
    prg_unbanked: bool = False


@dataclass
class Header:
    """What an iNES or NES 2.0 header says."""

    mapper: int
    submapper: int
    #: In 16 KiB units
    prg_banks: int
    #: In 8 KiB units. Zero for CHR RAM.
    chr_banks: int
    prg_ram_size: int
    chr_ram_size: int
    horizontal_mirroring: bool
    four_screen: bool
    trainer: bool


def parse_header(image: bytes) -> Header:
    if len(image) < HEADER_SIZE or image[:4] != b"NES\x1a":
        raise RomError("not an iNES image")
    flags6, flags7 = image[6], image[7]
    header = Header(
        mapper=(flags6 >> 4) | (flags7 & 0xF0),
        submapper=0,
        prg_banks=image[4],
        chr_banks=image[5],
        # iNES counts 8 KiB units, and zero means one, for old images
        prg_ram_size=(image[8] or 1) * 0x2000,
        chr_ram_size=0 if image[5] else CHR_BANK,
        horizontal_mirroring=not flags6 & 0x01,
        four_screen=bool(flags6 & 0x08),
        trainer=bool(flags6 & 0x04),
    )
    if flags7 & 0x0C == 0x08:  # NES 2.0
        header.mapper |= (image[8] & 0x0F) << 8
        header.submapper = image[8] >> 4
        prg_high, chr_high = image[9] & 0x0F, image[9] >> 4
        if 0x0F in (prg_high, chr_high):
            raise RomError("ROM sizes in NES 2.0's exponent form aren't supported")
        header.prg_banks |= prg_high << 8
        header.chr_banks |= chr_high << 8
        header.prg_ram_size = ram_size(image[10])
        header.chr_ram_size = ram_size(image[11])
    return header


def ram_size(shifts: int) -> int:
    """The total of NES 2.0's volatile (low nibble) and battery-backed (high
    nibble) sizes, each 64 bytes shifted left, or none for zero."""
    return sum(64 << shift for shift in (shifts & 0x0F, shifts >> 4) if shift)


def parse(image: bytes) -> Cartridge:
    header = parse_header(image)
    if header.mapper not in (0, 1):
        raise RomError(f"mapper {header.mapper} isn't supported, only NROM (mapper 0) and the MMC1 (mapper 1)")
    if header.four_screen:
        raise RomError("four-screen mirroring isn't supported")
    if header.mapper == 0:
        check_nrom(header)
    else:
        check_sxrom(header)
    start = HEADER_SIZE + (TRAINER_SIZE if header.trainer else 0)
    prg_end = start + header.prg_banks * PRG_BANK
    chr_end = prg_end + header.chr_banks * CHR_BANK
    if len(image) < chr_end:
        raise RomError(f"image is {len(image)} bytes, too short for its header ({chr_end})")
    prg, chr_rom = image[start:prg_end], image[prg_end:chr_end]
    if header.mapper == 0:
        return Cartridge(0, prg, chr_rom, horizontal_mirroring=header.horizontal_mirroring)
    return Cartridge(
        1,
        prg,
        chr_rom or bytes(CHR_BANK),
        prg_ram_size=header.prg_ram_size,
        chr_ram=not chr_rom,
        prg_unbanked=header.submapper == 5,
    )


def check_nrom(header: Header):
    if header.prg_banks not in (1, 2):
        raise RomError(f"{header.prg_banks} PRG banks: NROM has 1 or 2 (16 or 32 KiB)")
    if header.chr_banks != 1:
        raise RomError(f"{header.chr_banks} CHR banks: NROM has one, of ROM (CHR RAM isn't modeled)")


def check_sxrom(header: Header):
    prg_size, chr_size = header.prg_banks * PRG_BANK, header.chr_banks * CHR_BANK
    if prg_size not in (0x4000 << n for n in range(6)):
        raise RomError(f"{prg_size // 1024} KiB of PRG ROM: SxROM has 16 to 512 KiB, a power of two")
    if chr_size not in (0, *(0x2000 << n for n in range(5))):
        raise RomError(f"{chr_size // 1024} KiB of CHR ROM: SxROM has up to 128 KiB, a power of two")
    if chr_size and header.chr_ram_size:
        raise RomError("both CHR ROM and CHR RAM: SxROM has one or the other")
    if not chr_size and header.chr_ram_size != CHR_BANK:
        raise RomError(f"{header.chr_ram_size} bytes of CHR RAM: SxROM has 8 KiB")
    if header.prg_ram_size not in (0, 0x2000, 0x4000, 0x8000):
        raise RomError(f"{header.prg_ram_size} bytes of PRG RAM: SxROM has 0, 8, 16 or 32 KiB")
    # These use CHR lines that only some sizes of CHR leave spare
    if prg_size == PRG_ROM_512K and chr_size:
        raise RomError("512 KiB of PRG ROM with CHR ROM: SUROM and SXROM have CHR RAM")
    if header.prg_ram_size == 0x8000 and chr_size:
        raise RomError("32 KiB of PRG RAM with CHR ROM: SXROM has CHR RAM")
    if header.prg_ram_size == 0x4000 and chr_size > 0x10000:
        raise RomError("16 KiB of PRG RAM with 128 KiB of CHR ROM: SZROM has up to 64 KiB")
    if header.prg_ram_size == 0x4000 and prg_size == PRG_ROM_512K:
        raise RomError("16 KiB of PRG RAM with 512 KiB of PRG ROM: SUROM has 8 KiB, and SXROM 32")
    if header.submapper == 5 and prg_size != 0x8000:
        raise RomError("submapper 5 (SEROM, SHROM and SH1ROM) has 32 KiB of PRG ROM")


def blank() -> Cartridge:
    return Cartridge(0, bytes([0xEA]) * PRG_BANK, bytes(CHR_BANK), horizontal_mirroring=True)


def rom_constant(name: str, data: bytes) -> str:
    rows = [
        "        " + ", ".join(f'x"{byte:02X}"' for byte in data[offset:offset + 16])
        for offset in range(0, len(data), 16)
    ]
    return f"    constant {name}: rom_t(0 to {len(data) - 1}) := (\n" + ",\n".join(rows) + "\n    );\n"


def to_vhdl(cartridge: Cartridge, source: str) -> str:
    def boolean(value: bool) -> str:
        return "true" if value else "false"

    return (
        f"-- Generated by util/ines_to_vhdl.py from {source}. Don't edit.\n"
        "library ieee;\n"
        "use ieee.std_logic_1164.all;\n"
        "\n"
        "package cartridge_rom is\n"
        "    type rom_t is array(natural range <>) of std_ulogic_vector(7 downto 0);\n"
        f"    constant MAPPER: natural := {cartridge.mapper};\n"
        f"    constant NROM_256: boolean := {boolean(len(cartridge.prg) == 2 * PRG_BANK)};\n"
        f"    constant HORIZONTAL_MIRRORING: boolean := {boolean(cartridge.horizontal_mirroring)};\n"
        f"    constant PRG_RAM_SIZE: natural := {cartridge.prg_ram_size};\n"
        f"    constant CHR_RAM: boolean := {boolean(cartridge.chr_ram)};\n"
        f"    constant PRG_ROM_512K: boolean := {boolean(len(cartridge.prg) == PRG_ROM_512K)};\n"
        f"    constant PRG_UNBANKED: boolean := {boolean(cartridge.prg_unbanked)};\n"
        + rom_constant("PRG_ROM", cartridge.prg)
        + rom_constant("CHR_ROM", cartridge.chr)
        + "end package cartridge_rom;\n"
    )


def main(rom: Path, output: Path):
    if rom.exists():
        cartridge = parse(rom.read_bytes())
        source = rom.name
    else:
        print(f"warning: {rom} not found, building a blank cartridge", file=sys.stderr)
        cartridge = blank()
        source = "a blank cartridge"
    output.write_text(to_vhdl(cartridge, source))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python -m util.ines_to_vhdl <rom.nes> <output.vhdl>", file=sys.stderr)
        sys.exit(1)
    try:
        main(Path(sys.argv[1]), Path(sys.argv[2]))
    except RomError as error:
        print(f"error: {sys.argv[1]}: {error}", file=sys.stderr)
        sys.exit(1)
