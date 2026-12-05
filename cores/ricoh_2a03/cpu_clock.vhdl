library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The CPU clock: the master clock divided by twelve
--! @details The 2A03 takes the NES's master clock on its `CLK` pin
--! (21.48 MHz on NTSC consoles) and divides it by twelve for the CPU, so each
--! of Phi1 and Phi2 lasts six `CLK` cycles. See @ref Ricoh_2A03_clocks.
--!
--! **Divider.** The pad splits `CLK` into two phases that don't overlap, one
--! high while `CLK` is high and one while it's low. They clock a ring of six
--! stages. Each stage is a latch open while `CLK` is high, then one open
--! while it's low, which takes the first one's value inverted, so a stage is
--! a flip-flop whose output changes as `CLK` falls. The ring is a Johnson
--! counter: the first stage takes the sixth's output inverted, and each of
--! the others takes the one before it. A level takes six `CLK` cycles to go
--! around and comes back inverted, so the sixth stage's output, Phi0 (`clk0`),
--! toggles every six `CLK` cycles, as `CLK` falls.
--!
--! The six outputs have 64 states, but the ring runs through only 12 of them.
--! One gate brings it back to them: while the fifth stage's output is high
--! and the sixth's low, it sets stages two to five as `CLK` next falls. Of the
--! 12 states, that only happens in the one where stages one to five are all
--! high already, so there it changes nothing, but it clears a stray pattern
--! out of any other state. From any state at power-up, the ring is running
--! through the 12 within five `CLK` cycles. Reset doesn't stop it.
--!
--! Two more stages sit beside the ring on the die, cut off from it: nothing
--! drives the first one's input, and the second one's output goes nowhere.
--! They're left out. (With them, the ring would divide by sixteen, the PAL
--! 2A07's ratio.)
--!
--! **Phi1 and Phi2.** Phi0 is the 6502 core's clock input. On the die, the
--! core's own clock driver makes Phi2 from it, and Phi1 from its inverse,
--! each held off until the other has fallen. Here they're plain complements,
--! like the phases @ref mos_6502 takes. The APU, DMA and register decoder run
--! off the same two phases (the core's `clk1out` and `clk2out` outputs). A
--! CPU cycle starts with Phi1, as Phi0 falls.
--!
--! **M2.** The `M2` pin is Phi2, ORed with the fifth stage's first latch,
--! inverted: what the stage's output takes as `CLK` next falls. So M2 rises
--! as `CLK` rises, a `CLK` cycle and a half before Phi2, and falls with it. It's
--! high for 7.5 of the 12 `CLK` cycles, which gives memory longer to answer a
--! read. During reset (@ref Ricoh_2A03_Signal_RES), both transistors of its
--! driver turn off and the pin floats, unless @ref Ricoh_2A03_Signal_DBG is
--! high. Like the 2A03's other floating pins (see @ref ricoh_2a03),
--! `clock_M2` keeps its value, and `output_enable_M2` says whether the chip
--! drives the pin.
--!
--! Every latch is sampled on the @ref metaclock while its phase of `CLK` is
--! high, so each half of `CLK` must last at least one metaclock cycle. Phi0
--! changes a metaclock cycle after `CLK` falls.
--!
--! Visual 2A03: node 11669 `clk_in` (`CLK`), nodes 11300 and 11292 (its two
--! phases), node 11308 (the gate that keeps the ring in step), node 11235
--! `clk0` (Phi0), nodes 10357 `clk1out` and 10843 `clk2out` (Phi1 and Phi2),
--! and node 10743 `phi2`, which despite its name is the `M2` pad.
entity cpu_clock is
    port(
        --! The `CLK` pin, the master clock
        clock_CLK: in std_ulogic;
        --! @ref Ricoh_2A03_Signal_RES
        reset_RES: in std_ulogic;
        --! @ref Ricoh_2A03_Signal_DBG
        debug_DBG: in std_ulogic;
        --! @ref MOS_6502_Phi1
        phi1: out std_ulogic;
        --! @ref MOS_6502_Phi2
        phi2: out std_ulogic;
        --! The `M2` pin (@ref Ricoh_2A03_Signal_M2). Keeps its value while
        --! it floats.
        clock_M2: out std_ulogic;
        --! High while the 2A03 drives the `M2` pin: unless reset is held
        --! with DBG low
        output_enable_M2: out std_ulogic;
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity cpu_clock;

architecture rtl of cpu_clock is
    --! Each stage's first latch, open while `CLK` is high (nodes 13977,
    --! 13927, 13881, 13842, 13783 and 13718). Starts in step with
    --! `low_latches`: the start of Phi1.
    signal high_latches: std_ulogic_vector(1 to 6) := "111111";
    --! Each stage's second latch, open while `CLK` is low: the stage's output
    --! (nodes 13962, 13918, 13872, 13826, 13762 and 13706)
    signal low_latches: std_ulogic_vector(1 to 6) := "000000";
    --! Node 11308: the fifth stage's output is high and the sixth's low,
    --! which sets the second to fifth stages
    signal in_step: std_ulogic;
    --! Phi0 (`clk0`), the sixth stage's output
    signal clk0: std_ulogic;
begin
    in_step <= low_latches(5) and not low_latches(6);

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if clock_CLK = '1' then
                high_latches(1) <= low_latches(6);
                for stage in 2 to 5 loop
                    high_latches(stage) <= not (in_step or low_latches(stage - 1));
                end loop;
                high_latches(6) <= not low_latches(5);
            else
                low_latches <= not high_latches;
            end if;
        end if;
    end process;

    clk0 <= low_latches(6);
    phi1 <= not clk0;
    phi2 <= clk0;
    clock_M2 <= clk0 or not high_latches(5);
    output_enable_M2 <= debug_DBG or not reset_RES;
end architecture rtl;
