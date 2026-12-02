--! @file tmds_serializer.vhdl
--! @brief Serializes one TMDS channel's 10-bit characters
--! @details Sends each character one bit per bit clock, bit 0 first, as a
--! differential pair. A character lasts 10 bit clocks.
--!
--! The serializer latches `tmds_word` on the first bit clock of each
--! character (the 1st, 11th, 21st, ... rising edge), so the word only has to
--! be stable around that edge. Its bit counter starts at 0 when the FPGA is
--! configured, which is what frames the characters: there's no separate
--! framing input.

library ieee;
use ieee.std_logic_1164.all;

entity tmds_serializer is
    port (
        --! The bit clock, 10 times the TMDS clock
        bit_clock: in std_ulogic;
        --! The 10-bit character to send, bit 0 first
        tmds_word: in std_ulogic_vector(9 downto 0);
        --! The differential pair: bit 0 is the positive line, bit 1 the
        --! negative one
        differential_output: out std_ulogic_vector(1 downto 0) := "10"
    );
end tmds_serializer;

architecture rtl of tmds_serializer is
begin
    process(bit_clock)
        variable index: integer range 0 to 9 := 0;
        variable word: std_ulogic_vector(9 downto 0) := (others => '0');
    begin
        if rising_edge(bit_clock) then
            if index = 0 then
                word := tmds_word;
            end if;
            differential_output(0) <= word(index);
            differential_output(1) <= not word(index);
            if index = 9 then
                index := 0;
            else
                index := index + 1;
            end if;
        end if;
    end process;
end rtl;
