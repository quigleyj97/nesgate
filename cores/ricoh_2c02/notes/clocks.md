# Clocks {#Ricoh_2C02_clocks}

The 2C02 has one clock pin, `CLK`: 21.477272 MHz on NTSC consoles, six times
the colour subcarrier. Only the video generator's colour phase shifter uses it
directly. Everything else runs on the pixel clock, `CLK` divided by four.

## CLK {#Ricoh_2C02_CLK}

The master clock, split by the pad into `CLK` and `/CLK`. The phase shifter in
the @ref video_generator steps on both halves of it, so each colour phase is
half a `CLK` cycle.

## PCLK {#Ricoh_2C02_PCLK}

The pixel clock, 5.369318 MHz, made by the @ref pixel_clock. Like the 6502's
Phi1 and Phi2, it's used as two phases rather than as a clock edge:

```
CLK         _|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_
PCLK        _|‾‾‾‾‾‾‾|_______|‾‾‾‾‾‾‾|_______
/PCLK       ‾|_______|‾‾‾‾‾‾‾|_______|‾‾‾‾‾‾‾
dot         |  dot n         |  dot n+1      |
```

A dot (one pixel) is a PCLK phase followed by a `/PCLK` phase, each two `CLK`
cycles long. Most of the chip's sequential logic is a pair of latches, one
open in each phase:

- During `/PCLK`, the latches that sample the H/V decoders, and the counters'
  keep latches, take in the state for the next dot.
- During PCLK, the counters step and the control signals for the dot come out.

So the H and V counters show a dot's position from its PCLK phase (see
@ref hv_counter), and the timing generator's outputs for that position follow
a phase or a dot later, depending on how many latches they pass through.
@ref Ricoh_2C02_Signals lists each signal's timing.

During reset (@ref Ricoh_2C02_Signal_RES), the divider stops with PCLK high.

Visual 2C02: node 106 `pclk0` (PCLK), node 58 `pclk1` (`/PCLK`).

## Metaclock

Every latch is sampled on the @ref metaclock while its enable is high, like
the 6502 core's. A phase is two `CLK` cycles, and the phase shifter's latches
open on `CLK` and `/CLK`, so each half of `CLK` must last at least one
metaclock cycle, which makes each pixel clock phase at least four. The
testbenches use exactly that (see `ppu_clock.py`): on an FPGA, the metaclock
runs at twice `CLK`, about 43 MHz.
