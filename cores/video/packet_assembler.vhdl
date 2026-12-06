--! @file packet_assembler.vhdl
--! @brief Spreads a Data Island packet over its 32 characters, with its BCH
--! error correction
--! @details An HDMI packet (section 5.2.3.4 of the HDMI 1.4 specification)
--! is a 3-byte header and four 7-byte subpackets, sent over 32 characters.
--! Each is a block of a BCH code, which adds 8 parity bits: the header is a
--! BCH(32,24) block and each subpacket a BCH(64,56) block. The header goes
--! out one bit per character on bit 2 of channel 0, and subpacket `k` two
--! bits per character on bit `k` of channels 1 (its even bits) and 2 (its
--! odd bits), so every block takes the whole 32 characters. Each block's
--! data bits go first, byte 0 first and each byte bit 0 first, then its
--! parity bits.
--!
--! The parity bits are the remainder of dividing the block's data by the
--! generator polynomial G(x) = 1 + x^6 + x^7 + x^8, which makes the whole
--! block a multiple of G(x), taking the first bit sent as the highest power
--! of x. The assembler works the remainders out as the data goes out, one
--! bit at a time (two for the subpackets), like a CRC: each register holds
--! the remainder so far, the coefficient of x^7 in bit 0, the first parity
--! bit to be sent. Each data bit shifts it a power higher (a bit down), and
--! whenever that makes an x^8 it subtracts G(x), which toggles x^7, x^6 and
--! x^0 (bits 0, 1 and 7). By the time the data is sent, the register holds
--! the parity bits.
--!
--! The outputs are the current character's bits, for the
--! @ref terc4_encoder "TERC4 encoders" to register at the end of the pixel
--! clock cycle. `header` and `subpackets` must hold the packet for its 32
--! characters.

library ieee;
use ieee.std_logic_1164.all;

entity packet_assembler is
    port (
        --! The pixel clock: one cycle per character
        pixel_clock: in std_ulogic;
        --! The character is part of a packet
        in_packet: in std_ulogic;
        --! Which of the packet's characters it is
        packet_character: in natural range 0 to 31;
        --! The packet header: HB0 in bits 7-0, HB1 in 15-8 and HB2 in
        --! 23-16
        header: in std_ulogic_vector(23 downto 0);
        --! The four subpackets: subpacket `k` in bits `56k + 55` to `56k`,
        --! SB0 in its lowest byte
        subpackets: in std_ulogic_vector(223 downto 0);
        --! The header's bit for the character, for channel 0 bit 2
        header_bit: out std_ulogic;
        --! Channel 1's bits for the character: bit `k` is subpacket `k`'s
        --! even bit
        channel_1: out std_ulogic_vector(3 downto 0);
        --! Channel 2's bits: bit `k` is subpacket `k`'s odd bit
        channel_2: out std_ulogic_vector(3 downto 0)
    );
end packet_assembler;

architecture rtl of packet_assembler is
    --! Characters 0 to 23 send the header's data, 24 to 31 its parity
    constant HEADER_DATA: natural := 24;
    --! Characters 0 to 27 send the subpackets' data, 28 to 31 their parity
    constant SUBPACKET_DATA: natural := 28;

    --! One step of the division by G(x): the remainder after one more bit
    function divide(remainder: std_ulogic_vector(7 downto 0); data_bit: std_ulogic) return std_ulogic_vector is
        variable shifted: std_ulogic_vector(7 downto 0);
    begin
        shifted := '0' & remainder(7 downto 1);
        if (remainder(0) xor data_bit) = '1' then
            return shifted xor "10000011";
        end if;
        return shifted;
    end function;

    --! The header's remainder so far
    signal header_parity: std_ulogic_vector(7 downto 0) := (others => '0');
    --! Each subpacket's remainder so far: subpacket `k`'s in bits `8k + 7`
    --! to `8k`
    signal subpacket_parity: std_ulogic_vector(31 downto 0) := (others => '0');
    --! The header bit the character sends: data, or parity
    signal header_index: natural range 0 to HEADER_DATA - 1;
    signal header_parity_index: natural range 0 to 7;
    --! The pair of subpacket bits the character sends: data, or parity
    signal subpacket_index: natural range 0 to SUBPACKET_DATA - 1;
    signal subpacket_parity_index: natural range 0 to 3;
begin
    -- The character's place in each part of the block, kept in range for
    -- the bits it doesn't index
    header_index <= packet_character when packet_character < HEADER_DATA else 0;
    header_parity_index <= packet_character - HEADER_DATA when packet_character >= HEADER_DATA else 0;
    subpacket_index <= packet_character when packet_character < SUBPACKET_DATA else 0;
    subpacket_parity_index <= packet_character - SUBPACKET_DATA when packet_character >= SUBPACKET_DATA else 0;

    outputs: process(packet_character, header, subpackets, header_parity, subpacket_parity,
                     header_index, header_parity_index, subpacket_index, subpacket_parity_index)
    begin
        if packet_character < HEADER_DATA then
            header_bit <= header(header_index);
        else
            header_bit <= header_parity(header_parity_index);
        end if;
        for k in 0 to 3 loop
            if packet_character < SUBPACKET_DATA then
                channel_1(k) <= subpackets(56 * k + 2 * subpacket_index);
                channel_2(k) <= subpackets(56 * k + 2 * subpacket_index + 1);
            else
                channel_1(k) <= subpacket_parity(8 * k + 2 * subpacket_parity_index);
                channel_2(k) <= subpacket_parity(8 * k + 2 * subpacket_parity_index + 1);
            end if;
        end loop;
    end process outputs;

    remainders: process(pixel_clock)
        variable remainder: std_ulogic_vector(7 downto 0);
    begin
        if rising_edge(pixel_clock) then
            if in_packet = '0' or packet_character = 31 then
                -- Start the next packet from nothing
                header_parity <= (others => '0');
                subpacket_parity <= (others => '0');
            else
                if packet_character < HEADER_DATA then
                    header_parity <= divide(header_parity, header(header_index));
                end if;
                if packet_character < SUBPACKET_DATA then
                    for k in 0 to 3 loop
                        remainder := divide(subpacket_parity(8 * k + 7 downto 8 * k),
                                            subpackets(56 * k + 2 * subpacket_index));
                        remainder := divide(remainder, subpackets(56 * k + 2 * subpacket_index + 1));
                        subpacket_parity(8 * k + 7 downto 8 * k) <= remainder;
                    end loop;
                end if;
            end if;
        end if;
    end process remainders;
end rtl;
