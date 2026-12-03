--! @file tmds_serializer.vhdl
--! @brief Serializes the three TMDS channels' characters and the TMDS clock,
--! two bits per shift clock
--! @details Takes a character for each channel every pixel clock, and shifts
--! them out on a shift clock five times as fast, two bits per cycle for a
--! DDR output register (the ECP5's `ODDRX1F`) to send one on each edge. That
--! makes the bit rate ten times the pixel clock without running any logic
--! that fast.
--!
--! There are four lanes, in the order of the GPDI/HDMI pins: lanes 0-2 are
--! TMDS channels 0-2, and lane 3 is the TMDS clock. The clock lane sends
--! `0000011111` (bit 0 first) in step with the characters, so it's high for
--! the first half of each character, and it comes out of the same kind of
--! output register as the data, with the same delay.
--!
--! The pixel and shift clocks must come from the same PLL, so that each
--! pixel clock lasts exactly five shift clocks, but their phase doesn't
--! matter. The serializer finds the character boundaries itself: a register
--! clocked by the pixel clock toggles every cycle, and the shift clock
--! domain synchronizes it through two registers and loads the next
--! characters when it sees it change. `characters` is sampled 2 to 3 shift
--! clocks after the pixel clock edge, so it must come from registers clocked
--! by the pixel clock (the @ref tmds_encoder "encoders"), and it's stable
--! by then.
--!
--! With the two clocks' rising edges aligned, the characters latched on a
--! pixel clock edge go out on `lane_bits` from the third shift clock edge
--! after it.

library ieee;
use ieee.std_logic_1164.all;

entity tmds_serializer is
    port (
        --! The pixel clock: one cycle per character
        pixel_clock: in std_ulogic;
        --! Five times the pixel clock, from the same PLL
        shift_clock: in std_ulogic;
        --! The three channels' next characters, from registers clocked by
        --! `pixel_clock`: channel 0 in bits 9-0, 1 in 19-10 and 2 in 29-20.
        --! Bit 0 of each is sent first.
        characters: in std_ulogic_vector(29 downto 0);
        --! The next two bits of each lane, for a DDR output register: lane
        --! `n` in bits `2n + 1` and `2n`, and bit `2n` goes out first. Lanes
        --! 0-2 are the TMDS channels and lane 3 is the TMDS clock.
        lane_bits: out std_ulogic_vector(7 downto 0)
    );
end tmds_serializer;

architecture rtl of tmds_serializer is
    --! What the clock lane sends in each character, bit 0 first
    constant CLOCK_CHARACTER: std_ulogic_vector(9 downto 0) := "0000011111";

    --! Flips on every pixel clock, to tell the shift clock domain that
    --! there are new characters
    signal pixel_toggle: std_ulogic := '0';
    --! `pixel_toggle` in the shift clock domain: bit 2 samples it (and may go
    --! metastable), bit 1 is the synchronized value and bit 0 is the one
    --! before
    signal toggle_sync: std_ulogic_vector(2 downto 0) := (others => '0');
    --! The pixel clock has ticked, so load the next characters
    signal load: std_ulogic;
    --! The characters being sent, one 10-bit shift register per lane (lane
    --! `n` in bits `10n + 9` to `10n`), shifted down two bits per shift clock
    signal shift_register: std_ulogic_vector(39 downto 0) := (others => '0');
begin
    toggle: process(pixel_clock)
    begin
        if rising_edge(pixel_clock) then
            pixel_toggle <= not pixel_toggle;
        end if;
    end process toggle;

    load <= toggle_sync(1) xor toggle_sync(0);

    shift: process(shift_clock)
    begin
        if rising_edge(shift_clock) then
            toggle_sync <= pixel_toggle & toggle_sync(2 downto 1);
            if load = '1' then
                shift_register <= CLOCK_CHARACTER & characters;
            else
                for lane in 0 to 3 loop
                    shift_register(10 * lane + 9 downto 10 * lane) <=
                        "00" & shift_register(10 * lane + 9 downto 10 * lane + 2);
                end loop;
            end if;
        end if;
    end process shift;

    outputs: process(shift_register)
    begin
        for lane in 0 to 3 loop
            lane_bits(2 * lane + 1 downto 2 * lane) <= shift_register(10 * lane + 1 downto 10 * lane);
        end loop;
    end process outputs;
end rtl;
