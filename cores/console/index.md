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

## Tests

`harness.py` runs the clocks and the reset button, plugs a standard
controller into each port, and records every CPU cycle as `M2` falls. Test
programs (`programs.py`, built with its small assembler) write their results
to `$6000`, which nothing on the board answers, so the tests check what the
CPU read rather than peeking at RAM.

- `verify_nrom.py` checks the NROM board's wiring, for NROM-256 with vertical
  mirroring and NROM-128 with horizontal.
- `verify_motherboard.py` models an NROM cartridge in Python on the
  connector, and checks the work RAM's mirrors, open bus, both controller
  ports, and the PPU: its registers, CHR reads, nametable mirroring both ways,
  and its NMI. The PPU tests wait for two VBlanks, so they each take about
  half a minute. `test_render` fills the nametables, palette and OAM from a
  program, turns rendering on, and checks every pixel of a frame against the
  2C02's reference renderer (`cores/ricoh_2c02/reference.py`), at one
  metaclock per `CLK` half-cycle. The board's VRAM reads (the 74LS373 and the
  nametable RAM, both on the metaclock) arrive two metaclocks after ALE.
  Measured by adding delay until the frame breaks, the PPU samples its read
  data six to seven metaclocks after `/RD` falls, and an address-driven
  source like the nametable RAM has about twelve metaclocks to spare.
- `verify_console.py` runs the same PPU program on the whole console, with
  the ROMs on the NROM board's ports, in both of its variants.

## Not modeled

- The CIC lockout chip: the reset button drives `/RES` directly.
- The expansion port: `OUT0`-`OUT2` come out, but its data lines (`$4016`
  and `$4017`'s D1 and D2) are left pulled up, so they read zero.
- The cartridge's audio and EXP pins, and the analog mixing of the APU's
  channels.
- PRG RAM on NROM (only Family BASIC's board has it), and CHR RAM.
- Other types of mappers