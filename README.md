# NESgate

VHDL-based emulator for the NES, targetted at the ULX3S development board.

CI status: ![Github Actions CI badge](https://github.com/quigleyj97/nesgate/actions/workflows/synthesize.yml/badge.svg) ![Formal verification badge](https://github.com/quigleyj97/nesgate/actions/workflows/formal.yml/badge.svg)

Documentation: [quigleyj97.github.io/nesgate](https://quigleyj97.github.io/nesgate/md_README.html)

Bitstreams are compiled on each change via GitHub Actions and stored for 90 days. Download the latest here: [ulx3s bitstream](https://nightly.link/quigleyj97/nesgate/workflows/synthesize/main?preview)

See the [programming section](#HProgramming) for instructions on how to upload the bitstream to your board.

## Current status

### MOS 6502

@subpage MOS6502

The 6502 core has substantial portions of the datapath implemented, with a working
Arithmetic Logic Unit (ALU), register file, instruction decoder, random logic,
and data buses. BCD is unimplemented right now.

![Diagram of currently implemented components](./images/implemented.drawio.svg)

### Ricoh 2A03

@subpage Ricoh2A03

The 2A03 core extends the 6502 core, adding the Audio Processing Unit (APU),
Sprite Direct Memory Access (DMA) controller, debug registers, APU register
decoder, and the internal address mux.

### Ricoh 2C02

@subpage Ricoh2C02

The 2C02, or the Pixel Processing Unit (PPU), handles rendering sprites and
background tiles to the screen, as well as handling sprite 0 collision detection
and data reads/writes to CHR ROM.

![Diagram of currently implemented PPU elements](./images/implemented-2c02.drawio.svg)

### Console and Mappers

@subpage Console

The console core is the NES's motherboard, which wires the 2A03 and the 2C02
to their RAM, the address decoder, and the cartridge and controller ports,
and the cartridge boards that plug into it.

Currently supported mappers:

- NROM (mapper 0), in the console core
- SxROM, the boards with the MMC1 (mapper 1), in the console core

### Utility Cores

Some RTL blocks are also implemented as top-level cores:

 - @subpage ClockDivider
 - @subpage PhasedClockGen
 - @subpage Video
 - @subpage UsbHost
 - @ref blinky (a test core for verifying basic synthesis end-to-end)

## Building from source

### Prerequisites

The recommended toolchain is [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build),
which bundles GHDL, Yosys, nextpnr-ecp5 and ecppack for Linux and macOS
(including Apple Silicon). CI uses the release pinned in
`.github/actions/setup-oss-cad-suite/action.yml`, so use the same one locally. Building HDL
tools from source (especially for macOS) is a painful adventure through the
Dungeon Dimensions. You might even become unbearably knurd.

You'll also need Python 3.12 and pipenv. [`mise`](https://mise.jdx.dev) is a
useful tool to help with this, as it manages tooling for you. The `mise.toml`
file tracks what versions of which tools this repo needs. To setup with mise:

```
$ mise install && pip install pipenv
$ source /path/to/oss-cad-suite/environment
$ pipenv install --dev
$ pipenv run ./verify
$ pipenv run ./synth
```

`verify` lints the Python, runs every core's testbenches in parallel (set
`TEST_JOBS` to limit how many run at once), type-checks them, and checks that
every entity synthesizes on its own. `synth` builds the bitstream,
`build/toplevel.ulx3s.bit`. `verify` wipes `build/`, so run `synth` after it.
CI runs them in separate workflows (`verify.yml` and `synthesize.yml`).

If a tool isn't found on your PATH, the scripts fall back to running it in a
Docker container.

### Formal verification

NESGate's build supports formal verification of cores and subunits. This is done
via SymbiYosys, with harnesses written in Verilog (unfortunately) as SBY doesn't
yet support VHDL harnesses via the open source toolchain.

Running formal verification is done with the `./formal` script, which discovers
cores eligible for FV and attempts to verify them. If any fail, the script exits
with a non-zero exit code. It can be run via pipenv, like the verify script:

```sh
pipenv run ./formal
```

The runner analyzes every core into `build/`, then runs each executable
`cores/<name>/formal` hook from the repository root, with the build directory
as its first argument. It checks every core before failing, so all problems
are listed. Cores without a hook are skipped. Each task's results go in
`build/formal/`, and are merged into `build/formal/results.json` for CI, where the
`formal.yml` workflow runs them separately from the build.

### Programming

To load the resulting bitstream onto an FPGA board, use your favorite programmer.
For instance, this is the command for openFPGALoader:

```
openFPGALoader -b ulx3s -f ./build/toplevel.ulx3s.bit --unprotect-flash
```

## Organization

The project is broken down into individual, testable sub-modules in the `/cores`
folder, using some scripts to help with independent testing.

### Cores

Each core has an `analyze` script that imports each VHDL file into GHDL. It
recieves an argument to the build folder, which is necessary to ensure we can
CD into it and perform the analysis there. GHDL uses a `work-obj<STD>.cf` file
that records the _input_ paths for each file, not their absolute paths, and
it needs to be populated for elaboration to work because VHDL is a nightmare.

There is also a `test` script that is invoked to test the module independently,
this script receives the base directory to make invoking the python helpers
possible without having to actually install them as a full on module, but this
is not required.

### Targets

Right now, there's only one target supported- the ULX3S with the ECP5-85k. I
plan to extend the synthesis script to allow compilation for other targets as
well, but we'll cross that bridge when we get there.

For information on supported targets, see @subpage Nesgate_Targets