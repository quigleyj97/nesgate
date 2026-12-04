library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The Stack Pointer register (S) from the MOS 6502 CPU
--! @details Like the real register, S has two stages:
--!
--! - The input latch loads from SB while @ref MOS_6502_Signal_SB_S is
--!   asserted (during Phi1). Otherwise, during Phi1, it's refreshed from the
--!   output latch (@ref MOS_6502_Signal_S_S).
--! - The output latch loads from the input latch during Phi2, and drives SB
--!   (`S/SB`) and ADL (`S/ADL`).
--!
--! So a value loaded during Phi1 only reaches the outputs in Phi2, and S can
--! drive its old value onto a bus during the same Phi1 it loads a new one.
--! JSR relies on that: it parks the target's low byte in S, while S is still
--! addressing the stack.
--!
--! On the real chip, `S/SB`, `S/ADL` and `S/S` are all pass MOSFETs on the
--! output latch's node, so the refresh copies that node as the buses it's
--! joined to leave it: the output latch's value, ANDed with whatever else
--! drives SB or ADL. Since S drives the bus itself, that's the bus's value.
--! LAS relies on this: it puts S on SB, where it's wired-ANDed with the
--! operand, and the refresh takes S AND the operand back into S, without
--! `SB/S`. The random logic never enables `S/SB` and `S/ADL` together, so the
--! node never joins SB to ADL.
--!
--! Both latches are sampled on the @ref metaclock while their phase or load
--! signal is high, like the rest of this core's latches.
entity stack_pointer is
    port(
        --! @ref MOS_6502_Phi2. The output latch loads while this is high.
        phi2: in std_ulogic;
        --! @ref MOS_6502_Signal_S_SB
        signal_S_SB: in std_ulogic;
        --! @ref MOS_6502_Signal_S_ADL
        signal_S_ADL: in std_ulogic;
        --! @ref MOS_6502_Signal_SB_S
        signal_SB_S: in std_ulogic;
        --! @ref MOS_6502_Signal_S_S
        signal_S_S: in std_ulogic;
        --! @ref MOS_6502_SB, as resolved by @ref bus_multiplexer
        bus_SB_in: in std_ulogic_vector(7 downto 0);
        --! Drives @ref MOS_6502_SB, all ones (released) when not enabled
        bus_SB_out: out std_ulogic_vector(7 downto 0);
        --! @ref MOS_6502_ADL, as resolved by @ref bus_multiplexer
        bus_ADL_in: in std_ulogic_vector(7 downto 0);
        --! Drives @ref MOS_6502_ADL, all ones (released) when not enabled
        bus_ADL_out: out std_ulogic_vector(7 downto 0);
        --! Clock to drive the latch circuitry
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity stack_pointer;

architecture rtl of stack_pointer is
    --! A bus that a pass MOSFET can join to the output latch's node, or all
    --! ones (the identity for a wired-AND) when the pass MOSFET is off
    function joined(level: std_ulogic_vector(7 downto 0); connect: std_ulogic) return std_ulogic_vector is
    begin
        if connect = '1' then
            return level;
        end if;
        return (7 downto 0 => '1');
    end function;

    --! The input latch, loaded from SB
    signal input_latch: std_ulogic_vector(7 downto 0) := (others => '0');
    --! The output latch, loaded from the input latch during Phi2
    signal register_value: std_ulogic_vector(7 downto 0) := (others => '0');
begin
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if signal_SB_S = '1' then
                input_latch <= bus_SB_in;
            elsif signal_S_S = '1' then
                input_latch <= register_value
                    and joined(bus_SB_in, signal_S_SB)
                    and joined(bus_ADL_in, signal_S_ADL);
            end if;
            if phi2 = '1' then
                register_value <= input_latch;
            end if;
        end if;
    end process;
    bus_SB_out <= register_value when signal_S_SB = '1' else (others => '1');
    bus_ADL_out <= register_value when signal_S_ADL = '1' else (others => '1');
end architecture rtl;
