# Clocks {#Ricoh_2A03_clocks}

The 2A03 has one clock pin, `CLK`, the NES's main clock: 21.477272 MHz on
NTSC consoles, the same clock the 2C02 takes. The @ref cpu_clock divides it by
twelve into the 6502's two-phase clock, Phi1 and Phi2 (see
@ref MOS_6502_clocks), which the 2A03 runs everything else off, and drives the
`M2` pin. Most of the APU runs at half the CPU's rate, on two more clocks
made by the @ref aclk_generator.

## CLK, Phi1, Phi2 and M2

A CPU cycle is twelve `CLK` cycles: six of Phi1, then six of Phi2. Both
phases change as `CLK` falls. `M2`, the CPU clock the rest of the board sees,
rises a `CLK` cycle and a half before Phi2, and falls with it:

```
CLK     ‾‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_
Phi1    __|‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾|_______________________|‾
Phi2    ‾‾|_______________________|‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾|_
M2      ‾‾|_________________|‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾|_
          | CPU cycle                                     |
```

So `M2` is high for 15 of the cycle's 24 `CLK` half-cycles, as NESdev
documents for the 2A03G, and a CPU cycle starts as it falls. During reset it
floats, like the address pins, unless DBG is high.

The divider is a ring of latches that runs all the time, reset or not, and
finds its way into step from whatever state it powers up in.

## ACLK1 and ACLK2

An APU cycle is two CPU cycles. ACLK1 is high during the Phi1 of the first,
and ACLK2 during the Phi1 of the second:

```
CPU cycle   |    n    |   n+1   |   n+2   |   n+3

Phi1        |‾‾‾‾|____|‾‾‾‾|____|‾‾‾‾|____|‾‾‾‾|____

Phi2        |____|‾‾‾‾|____|‾‾‾‾|____|‾‾‾‾|____|‾‾‾‾

ACLK1       |‾‾‾‾|______________|‾‾‾‾|______________

ACLK2       __________|‾‾‾‾|______________|‾‾‾‾|____
```

Both are low during Phi2, which is when the CPU writes the APU's registers,
so a register write never lands in the middle of a counter step.

Most of the APU's sequential logic is a pair of latches, one open during each
phase:

- During ACLK1, the counters' carry latches work out their next values (see
  @ref apu_counter), and the control logic latches the state it'll act on.
- During ACLK2, the counters step or reload, and the LFSRs shift.

So the APU's control logic acts on the state as of the last ACLK1, which is
why a channel can take an APU cycle or two to respond to a register write.

The triangle channel's frequency and output counters are the exception: they
run on Phi1 and Phi2 instead, so they step every CPU cycle.

During reset (@ref Ricoh_2A03_Signal_RES), ACLK1 and ACLK2 are both high in
every Phi1, so the counters cleared by reset see both phases. After reset,
ACLK1 comes first.

## Quarter and half frames

The @ref frame_counter divides ACLK further, into the quarter frame
(@ref Ricoh_2A03_Signal_LFO1, about 240 Hz) and the half frame
(@ref Ricoh_2A03_Signal_LFO2, about 120 Hz). Both are pulses during ACLK2.

## Metaclock

Every latch is sampled on the @ref metaclock while its enable is high, like
the 6502 core's. The @ref cpu_clock's latches open on `CLK` and its inverse,
so each half of `CLK` must last at least one metaclock cycle, which makes each
of Phi1 and Phi2 at least twelve. That's well over what the rest of the chip
needs: its longest chains of same-phase latches are two deep, so by the
6502's rule each phase needs three. The testbenches run `CLK` at its fastest
(see `harness.py`): on an FPGA, the metaclock would run at twice `CLK`, about
43 MHz, as for the 2C02.

Phi0 changes a metaclock cycle after `CLK` falls, and the latches take the new
phase on the metaclock edge after that.
