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
- Peripherals
  - [x] @ref standard_controller
- Video output
  - [x] @ref frame_capture
  - [x] @ref ntsc_palette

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

## Tests

`harness.py` runs the clocks and the reset button, plugs a standard
controller into each port, and records every CPU cycle as `M2` falls. Test
programs (`programs.py`, built with its small assembler) write their results
to `$6000`, which nothing on the board answers, so the tests check what the
CPU read rather than peeking at RAM.

## Not modeled

- The CIC lockout chip: the reset button drives `/RES` directly.
- The expansion port: `OUT0`-`OUT2` come out, but its data lines (`$4016`
  and `$4017`'s D1 and D2) are left pulled up, so they read zero.
- The cartridge's audio and EXP pins, and the analog mixing of the APU's
  channels.
- PRG RAM on NROM (only Family BASIC's board has it), and CHR RAM.
- Other types of mappers