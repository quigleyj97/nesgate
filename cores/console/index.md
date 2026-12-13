# Console Core {#Console}

This core is the NES around its chips: the @ref motherboard, which wires the
@ref ricoh_2a03 and @ref ricoh_2c02 to RAM, the address decoder, and the
cartridge and controller ports, and the cartridge (mappers) that plug into it.
The @ref console is the top-level core that connects everything together.

## Subunits

- [x] @ref motherboard
- [x] @ref console
- Mappers
  - [x] @ref nrom (mapper 0)
  - [x] @ref sxrom (mapper 1), with the @ref mmc1
- Peripherals
  - [x] @ref standard_controller
- Video output
  - [x] @ref frame_capture
  - [x] @ref ntsc_palette
- Audio output
  - [x] @ref audio_mixer

## Mappers

Each mapper is a cartridge board on the motherboard's cartridge connector. The
@ref console entity's `mapper` generic picks the board, and the rest of its
generics are the boards' options. A board's RAMs are inside it, and its ROMs
are outside the console, on the `prg_rom_*` and `chr_rom_*` ports.

`util/ines_to_vhdl.py` turns an iNES or NES 2.0 file into a package with the
ROMs' contents and the generics, for a synthesis top level. An iNES header
can't tell the SxROM boards with more than 8 KiB of PRG RAM (SOROM, SXROM and
SZROM) from the others unless its PRG RAM byte is set, so those games need a
NES 2.0 header.

## Video output

The 2C02 makes composite video. For digital video (the ULX3S target's
HDMI), two entities stand in for a TV:

- @ref frame_capture finds where each dot goes from the composite signal's
  sync, the way a TV does, and writes the picture into a 256x240 frame
  buffer, a line at a time.
- @ref ntsc_palette turns each of the 64 colours into RGB, decoded from the
  DAC levels in @ref video_generator.

Neither shows emphasis (`$PPUMASK` bits 5-7), since the 2C02 core doesn't
put those bits out.

## Audio output

The 2A03 turns its channels into sound with two DACs on the die, which the
motherboard mixes and filters. For digital audio (the ULX3S target's HDMI),
@ref audio_mixer stands in for them: it mixes the channels' levels with
NESdev's lookup tables for the DACs, then filters the mix like the NES's
output stage (high-pass at 90 Hz and 440 Hz, low-pass at 14 kHz), so that
silence is 0. Its output is a 16-bit level on the @ref metaclock.

## Tests

`harness.py` runs the clocks and the reset button, plugs a standard
controller into each port, and records every CPU cycle as `M2` falls. Test
programs (`programs.py`, built with its small assembler) write their results
to `$6000`, which nothing on an NROM board answers (on SxROM it's PRG RAM),
so the tests check what the CPU read rather than peeking at RAM.

## Not modeled

- The CIC lockout chip: the reset button drives `/RES` directly.
- The expansion port: `OUT0`-`OUT2` come out, but its data lines (`$4016`
  and `$4017`'s D1 and D2) are left pulled up, so they read zero.
- The cartridge's audio and EXP pins. The @ref audio_mixer mixes only the
  APU's channels, from NESdev's tables rather than the DACs' circuit.
- PRG RAM on NROM (only Family BASIC's board has it), and CHR RAM on it.
- The battery that keeps some SxROM boards' PRG RAM: it starts zeroed at
  power-on, so saved games are lost.
- The MMC1A (mapper 155), which can't disable the PRG RAM.
- Other types of mappers