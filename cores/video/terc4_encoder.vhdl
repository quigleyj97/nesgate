--! @file terc4_encoder.vhdl
--! @brief Encodes 4 bits of a Data Island into a TERC4 character
--! @details HDMI sends Data Islands (its packets) with TMDS Error Reduction
--! Coding (TERC4, section 5.4.3 of the HDMI 1.4 specification): each TMDS
--! clock, each channel sends one of 16 characters for a 4-bit word. Like
--! TMDS's video characters, they have five or fewer transitions, which tells
--! them apart from control characters, and their ones and zeros are
--! balanced, so they don't affect the line's DC balance.
--!
--! Two of HDMI's guard bands are TERC4 characters too: the Video Leading
--! Guard Band on channels 0 and 2 is the character for `1000`, and the Data
--! Island Guard Band on channel 0 is the one for `11`, VSYNC, HSYNC.
--!
--! Like the @ref tmds_encoder, it registers the character on the TMDS clock,
--! and bit 0 of `output_signal` is the first bit on the wire.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity terc4_encoder is
    port (
        --! The TMDS clock, one cycle per character (the pixel clock)
        tmds_clock: in std_ulogic;
        --! The word to encode, D3-D0
        data: in std_ulogic_vector(3 downto 0);
        --! The character, registered on the TMDS clock
        output_signal: out std_ulogic_vector(9 downto 0) := (others => '0')
    );
end terc4_encoder;

architecture rtl of terc4_encoder is
    type code_t is array(0 to 15) of std_ulogic_vector(9 downto 0);
    --! The TERC4 character for each word, `q_out[9:0]`
    constant CODE: code_t := (
        "1010011100", "1001100011", "1011100100", "1011100010",
        "0101110001", "0100011110", "0110001110", "0100111100",
        "1011001100", "0100111001", "0110011100", "1011000110",
        "1010001110", "1001110001", "0101100011", "1011000011"
    );
begin
    process(tmds_clock)
    begin
        if rising_edge(tmds_clock) then
            output_signal <= CODE(to_integer(unsigned(data)));
        end if;
    end process;
end rtl;
