library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The 9-bit H or V counter
--! @details The H counter counts the dots of a scanline (0-340) and the V
--! counter the scanlines of a frame (0-261). Neither ever wraps on its own:
--! the @ref ppu_timing_generator clears them (@ref Ricoh_2C02_Signal_HC,
--! @ref Ricoh_2C02_Signal_VC). They're the same 9-bit ripple counter, except
--! that the H counter's carry in is tied high, so it steps every dot, while
--! the V counter's is @ref Ricoh_2C02_Signal_V_IN, so it steps once a line.
--!
--! Each bit is a loop of two latches:
--!
--! - The keep latch opens during `/PCLK`. It stores the bit's next value: the
--!   bit toggled if the carry into it is set, otherwise unchanged.
--! - The output latch opens during PCLK, and takes the keep latch's value,
--!   or zero while `clear` is high. During `/PCLK` it refreshes itself.
--!
--! So the counter works out its next value during `/PCLK`, and moves to it
--! during the following PCLK: a dot's count is valid from its PCLK phase.
--! @ref Ricoh_2C02_Signal_RES forces every output to zero while it's high,
--! without going through the latches.
--!
--! The real counters speed up the carry into bit 5 with a 5-input NOR of the
--! low bits. It computes the same carry as the ripple chain, so it isn't
--! modeled separately.
--!
--! Both latches are sampled on the @ref metaclock while their enable is high.
entity hv_counter is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_RES
        reset_RES: in std_ulogic;
        --! Clear the counter on the next PCLK (@ref Ricoh_2C02_Signal_HC or
        --! @ref Ricoh_2C02_Signal_VC)
        clear: in std_ulogic;
        --! The carry into bit 0: high to count. Tied high for the H counter,
        --! @ref Ricoh_2C02_Signal_V_IN for the V counter.
        carry_in: in std_ulogic;
        --! The count
        value_out: out std_ulogic_vector(8 downto 0);
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity hv_counter;

architecture rtl of hv_counter is
    --! The keep latches: each bit's next value
    signal keep: std_ulogic_vector(8 downto 0) := (others => '0');
    --! The output latches, which store each bit inverted
    signal n_value: std_ulogic_vector(8 downto 0) := (others => '1');
    signal value: std_ulogic_vector(8 downto 0);
    --! `carries(i)` is the carry into bit `i`
    signal carries: std_ulogic_vector(8 downto 0);
begin
    value <= not n_value when reset_RES = '0' else (others => '0');

    -- Each bit's carry out is NOR(/out, /carry in): it reads the output
    -- latch itself, not the reset-gated output
    carry_chain: process(n_value, carry_in)
        variable carry: std_ulogic;
    begin
        carry := carry_in;
        for i in 0 to 8 loop
            carries(i) <= carry;
            carry := carry and not n_value(i);
        end loop;
    end process;

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if n_pclk = '1' then
                for i in 0 to 8 loop
                    -- The carry multiplexer picks the bit or its complement
                    if carries(i) = '1' then
                        keep(i) <= value(i);
                    else
                        keep(i) <= n_value(i);
                    end if;
                end loop;
            end if;

            if pclk = '1' then
                n_value <= keep or (keep'range => clear);
            else
                n_value <= not value;
            end if;
        end if;
    end process;

    value_out <= value;
end architecture rtl;
