library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The H and V decoders, which pick out the dots and scanlines the
--! @ref ppu_timing_generator acts on
--! @details Both decoders are NOR-plane PLAs, like the 6502's decoder ROM.
--! Each row is a multi-input NOR gate whose inputs are some of the counter's
--! bits and their complements: a row's output is high only when none of the
--! inputs it has a transistor on is high. So a row matches one value, or a
--! range of values when it leaves some bits out.
--!
--! The H decoder has two more inputs, @ref Ricoh_2C02_Signal_VB and
--! @ref Ricoh_2C02_Signal_BLNK, which cut off the rows that only matter
--! during the picture or while rendering.
--!
--! The rows, and the dots or lines each one matches (NTSC):
--!
--! | H row | Dots | Cut off by | Used for |
--! |---|---|---|---|
--! | 0 | 279 | | Front porch flip-flop |
--! | 1 | 256 | | Front porch flip-flop |
--! | 2 | 65 | BLNK | @ref Ricoh_2C02_Signal_S_EV |
--! | 3 | 0-7, 256-263 | | `CLIP_O`, `CLIP_B` |
--! | 4 | 0-255 | VB | `CLIP_O`, `CLIP_B` |
--! | 5 | 339 | BLNK | @ref Ricoh_2C02_Signal_Z_HPOS, @ref Ricoh_2C02_Signal_EVAL |
--! | 6 | 63 | BLNK | @ref Ricoh_2C02_Signal_EVAL |
--! | 7 | 255 | BLNK | @ref Ricoh_2C02_Signal_E_EV, @ref Ricoh_2C02_Signal_EVAL |
--! | 8 | 0-63 | BLNK | @ref Ricoh_2C02_Signal_I_OAM2 |
--! | 9 | 256-319 | BLNK | @ref Ricoh_2C02_Signal_OBJ_READ |
--! | 10 | 0-255 | VB, BLNK | @ref Ricoh_2C02_Signal_VIS |
--! | 11 | 0-1 of every 8 | BLNK | @ref Ricoh_2C02_Signal_F_NT |
--! | 12 | 6-7 of every 8 | | @ref Ricoh_2C02_Signal_F_TB |
--! | 13 | 4-5 of every 8 | | @ref Ricoh_2C02_Signal_F_TA |
--! | 14 | 320-335 | BLNK | @ref Ricoh_2C02_Signal_FO |
--! | 15 | 0-255 | BLNK | @ref Ricoh_2C02_Signal_FO |
--! | 16 | 2-3 of every 8 | | @ref Ricoh_2C02_Signal_F_AT |
--! | 17 | 270 | | Back porch flip-flop |
--! | 18 | 328 | | Back porch flip-flop |
--! | 19 | 279 | | HBlank flip-flop |
--! | 20 | 304 | | HBlank flip-flop |
--! | 21 | 323 | | Color burst flip-flop |
--! | 22 | 308 | | Color burst flip-flop |
--! | 23 | 340 | | @ref Ricoh_2C02_Signal_HC, @ref Ricoh_2C02_Signal_V_IN |
--!
--! | V row | Lines | Used for |
--! |---|---|---|
--! | 0 | 247 | VSync flip-flop |
--! | 1 | 244 | VSync flip-flop |
--! | 2 | 261 | Picture flip-flop |
--! | 3 | 241 | Picture flip-flop |
--! | 4 | 241 | `/VSET`, the start of vertical blank |
--! | 5 | 0 | VBlank flip-flop |
--! | 6 | 240 | VBlank and BLNK flip-flops |
--! | 7 | 261 | BLNK flip-flop |
--! | 8 | 261 | @ref Ricoh_2C02_Signal_RESCL |
--!
--! The PAL 2C07's rows match different values, and its V decoder has a
--! tenth row. Only the NTSC 2C02's are modeled.
entity hv_decoder is
    port(
        --! The H counter
        h_in: in std_ulogic_vector(8 downto 0);
        --! The V counter
        v_in: in std_ulogic_vector(8 downto 0);
        --! @ref Ricoh_2C02_Signal_VB
        vblank_VB: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BLNK
        blank_BLNK: in std_ulogic;
        --! The H decoder's rows
        h_rows_HPLA: out std_ulogic_vector(23 downto 0);
        --! The V decoder's rows
        v_rows_VPLA: out std_ulogic_vector(8 downto 0)
    );
end entity hv_decoder;

architecture rtl of hv_decoder is
    --! A row's transistors, over the inputs `H8 /H8 H7 /H7 ... H0 /H0 VB
    --! BLNK`, left to right: a `1` pulls the row low while that input is high
    type h_plane_t is array(0 to 23) of std_ulogic_vector(19 downto 0);
    constant H_PLANE: h_plane_t := (
        "01101010011001010100",
        "01101010101010101000",
        "10100110101010100101",
        "00101010101000000000",
        "10000000000000000010",
        "01100110011010010101",
        "10101001010101010101",
        "00010101010101010101",
        "10101000000000000001",
        "01101000000000000001",
        "10000000000000000011",
        "00000000000010100001",
        "00000000000001010000",
        "00000000000001100000",
        "01000110100000000001",
        "10000000000000000001",
        "00000000000010010000",
        "01101010100101011000",
        "01100110100110101000",
        "01101010011001010100",
        "01101001011010101000",
        "01100110101010010100",
        "01101001011001101000",
        "01100110011001101000"
    );
    --! Likewise over `V8 /V8 ... V0 /V0`
    type v_plane_t is array(0 to 8) of std_ulogic_vector(17 downto 0);
    constant V_PLANE: v_plane_t := (
        "000101010110010101",
        "000101010110011010",
        "011010101010011001",
        "000101010110101001",
        "000101010110101001",
        "101010101010101010",
        "000101010110101010",
        "011010101010011001",
        "011010101010011001"
    );
    --! The H decoder's input lines, in the same order as `H_PLANE`
    signal h_lines: std_ulogic_vector(19 downto 0);
    --! The V decoder's input lines, in the same order as `V_PLANE`
    signal v_lines: std_ulogic_vector(17 downto 0);
begin
    lines: process(h_in, v_in, vblank_VB, blank_BLNK)
    begin
        for i in 0 to 8 loop
            h_lines(2 * i + 3) <= h_in(i);
            h_lines(2 * i + 2) <= not h_in(i);
            v_lines(2 * i + 1) <= v_in(i);
            v_lines(2 * i) <= not v_in(i);
        end loop;
        h_lines(1) <= vblank_VB;
        h_lines(0) <= blank_BLNK;
    end process;

    rows: process(h_lines, v_lines)
    begin
        for row in H_PLANE'range loop
            if (H_PLANE(row) and h_lines) = (h_lines'range => '0') then
                h_rows_HPLA(row) <= '1';
            else
                h_rows_HPLA(row) <= '0';
            end if;
        end loop;
        for row in V_PLANE'range loop
            if (V_PLANE(row) and v_lines) = (v_lines'range => '0') then
                v_rows_VPLA(row) <= '1';
            else
                v_rows_VPLA(row) <= '0';
            end if;
        end loop;
    end process;
end architecture rtl;
