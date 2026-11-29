library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The pixel clock: the master clock divided by four
--! @details Everything on the 2C02 except the video phase shifter runs on the
--! pixel clock, PCLK, which is the `CLK` pin (21.48 MHz on NTSC consoles)
--! divided by four. The divider is a ring of four latches, opened
--! alternately by `/CLK` and `CLK`, each taking the previous one's inverted
--! output. The first latch's input is a NOR of reset and the last latch's
--! inverted output, so the ring has an odd number of inversions and flips
--! every two `CLK` cycles. Reset (@ref Ricoh_2C02_Signal_RES) grounds the
--! first latch's input, which stops the ring with PCLK low.
--!
--! Below the divider, a set-reset flip-flop splits the last latch's inverted
--! output into the two phases every other part of the chip uses,
--! @ref Ricoh_2C02_PCLK "PCLK" (that output) and `/PCLK` (its complement).
--! They're always complementary: a dot (one pixel) is a PCLK phase followed
--! by a `/PCLK` phase, each two `CLK` cycles long. Both change as `CLK`
--! rises, when the last latch opens.
--!
--! Every latch is sampled on the @ref metaclock while its enable is high, so
--! each `CLK` half-cycle must last at least one metaclock cycle.
entity pixel_clock is
    port(
        --! The `CLK` pin, the master clock
        clock_CLK: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_RES
        reset_RES: in std_ulogic;
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: out std_ulogic;
        --! `/PCLK`, the complement of `pclk`
        n_pclk: out std_ulogic;
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity pixel_clock;

architecture rtl of pixel_clock is
    --! The four divider latches, in ring order. Each stores its input, the
    --! previous latch's output inverted.
    signal divider: std_ulogic_vector(1 to 4) := "0101";
    --! The phase splitter flip-flop: PCLK
    signal phase: std_ulogic := '0';
begin
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if clock_CLK = '0' then
                -- The first latch's input is NOR(RES, /latch4)
                divider(1) <= divider(4) and not reset_RES;
                divider(3) <= not divider(2);
            else
                divider(2) <= not divider(1);
                divider(4) <= not divider(3);
            end if;
            -- The splitter is set by the last latch's inverted output
            phase <= not divider(4);
        end if;
    end process;

    pclk <= phase;
    n_pclk <= not phase;
end architecture rtl;
