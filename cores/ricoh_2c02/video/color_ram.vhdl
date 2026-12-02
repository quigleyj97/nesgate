library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

--! @file
--! @brief The palette: the colour RAM and its colour buffer
--! @details The colour RAM holds the 32 palette entries, 6 bits each: bits
--! 0-3 are the chroma (the hue, CC), bits 4-5 the luma (LL). Each dot, it
--! looks up the palette address from the @ref picture_multiplexer
--! (@ref Ricoh_2C02_Signal_PAL) into the colour buffer (CB), which feeds the
--! @ref video_generator. The CPU reads and writes it through the same
--! buffer, via `$PPUDATA`.
--!
--! **The array.** The cells are 4T SRAM: a column for each value of PAL3-2,
--! and a row for each value of PAL4, PAL1 and PAL0, except that rows 0 and 4
--! share a word line. So an address with PAL1-0 both 0 is the same cell
--! whatever PAL4 is: `$3F10`, `$3F14`, `$3F18` and `$3F1C` are `$3F00`,
--! `$3F04`, `$3F08` and `$3F0C`. That's 28 cells of 6 bits. The bit lines
--! precharge during PCLK, and the word line opens during `/PCLK`, when the
--! colour buffer, a set-reset latch on each pair of bit lines, senses the
--! cell. Here the cells are an array the FPGA can map to RAM, indexed by the
--! address with PAL4 cleared when PAL1-0 are 0.
--!
--! **The colour buffer.** Each bit's output goes through a chain of latches
--! on its way to the video generator, which delays the luma bits one dot
--! more than the chroma bits (Visual 2C02 calls them `+/pal_d0_out` and
--! `+++/pal_d4_out`). The chroma has to wait for the video generator's own
--! pair of latches, so the two come out together. So a colour read during a
--! dot's `/PCLK` is on @ref Ricoh_2C02_Signal_CC from that `/PCLK`, and on
--! @ref Ricoh_2C02_Signal_LL from the next dot's `/PCLK`.
--!
--! The chroma bits pass only while `/BW` is high: while the dot is in the
--! picture (@ref Ricoh_2C02_Signal_PICTURE) or the CPU is reading the
--! palette, and greyscale (@ref Ricoh_2C02_Signal_BnW) is off. Otherwise
--! they're 0, so the colour is from the grey column `$x0`: greyscale ANDs
--! each colour with `$30`, without touching the RAM.
--!
--! **The CPU.** While @ref Ricoh_2C02_Signal_TH_MUX is high, the VRAM
--! address is in the palette, and the multiplexer passes it to PAL. Then:
--!
--! - A `$PPUDATA` read (@ref Ricoh_2C02_Signal_R7) drives the colour buffer,
--!   two latches on, onto bits 0-5 of @ref Ricoh_2C02_DB (`#CB/DB`). Bits
--!   6-7 aren't driven, so they're open bus. Greyscale applies here too.
--! - A `$PPUDATA` write ends with @ref Ricoh_2C02_Signal_DB_PAR. Latched during
--!   PCLK, it drives DB onto the bit lines during the next `/PCLK`
--!   (`#DB/CB`), so the addressed cell and the colour buffer both take bits
--!   0-5 of DB. The CPU has let go of DB by then, so this relies on the bus
--!   keeping its last value.
--!
--! Every latch is sampled on the @ref metaclock while its enable is high.
--! A read goes through the buffer and its first latch in the same `/PCLK`,
--! so each phase must last at least two metaclock cycles.
entity color_ram is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_PAL, from the @ref picture_multiplexer
        palette_address_PAL: in std_ulogic_vector(4 downto 0);
        --! @ref Ricoh_2C02_Signal_R7: the CPU is reading `$PPUDATA`
        read_R7: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_TH_MUX: the VRAM address is in the palette
        direct_color_TH_MUX: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_DB_PAR: a `$PPUDATA` write is putting DB out
        data_out_DB_PAR: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_PICTURE: the dot is in the picture
        picture_PICTURE: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BnW: greyscale (`$PPUMASK` bit 0)
        greyscale_BnW: in std_ulogic;
        --! @ref Ricoh_2C02_DB
        bus_DB_in: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_DB: bits 0-5 are the colour while the CPU reads
        --! the palette. All ones otherwise.
        bus_DB_out: out std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_CC, the chroma, to the
        --! @ref video_generator
        chroma_CC: out std_ulogic_vector(3 downto 0);
        --! @ref Ricoh_2C02_Signal_LL, the luma, to the @ref video_generator
        luma_LL: out std_ulogic_vector(1 downto 0);
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity color_ram;

architecture rtl of color_ram is
    type cells_t is array(0 to 31) of std_ulogic_vector(5 downto 0);
    --! The cells. Entries 16, 20, 24 and 28 are never used: rows 0 and 4
    --! share their word line.
    signal cells: cells_t := (others => (others => '0'));
    --! The cell the word lines select
    signal cell_index: natural range 0 to 31;
    --! `#CB/DB`: the CPU is reading the palette
    signal CB_DB: std_ulogic;
    --! @ref Ricoh_2C02_Signal_DB_PAR, latched during PCLK
    signal db_par_latch: std_ulogic := '0';
    --! `#DB/CB`: DB is on the bit lines, writing the cell
    signal DB_CB: std_ulogic;
    --! `/BW`: the chroma bits pass
    signal BW: std_ulogic;
    --! The colour buffer's latches
    signal buffer_CB: std_ulogic_vector(5 downto 0) := (others => '0');
    --! The colour buffer's outputs, chroma gated by `/BW`
    signal buffer_out: std_ulogic_vector(5 downto 0);
    --! The output chain: latched during `/PCLK`, then PCLK, then (luma
    --! only) `/PCLK` again
    signal delay_1: std_ulogic_vector(5 downto 0) := (others => '0');
    signal delay_2: std_ulogic_vector(5 downto 0) := (others => '0');
    signal delay_3: std_ulogic_vector(5 downto 4) := (others => '0');
begin
    cell_index <= to_integer(unsigned(palette_address_PAL(3 downto 0)))
        when palette_address_PAL(1 downto 0) = "00"
        else to_integer(unsigned(palette_address_PAL));

    CB_DB <= read_R7 and direct_color_TH_MUX;
    DB_CB <= db_par_latch and direct_color_TH_MUX;
    BW <= (CB_DB or picture_PICTURE) and not greyscale_BnW;
    buffer_out <= buffer_CB(5 downto 4) & (buffer_CB(3 downto 0) and (3 downto 0 => BW));

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if pclk = '1' then
                db_par_latch <= data_out_DB_PAR;
                delay_2 <= delay_1;
            end if;
            if n_pclk = '1' then
                if DB_CB = '1' then
                    cells(cell_index) <= bus_DB_in(5 downto 0);
                    buffer_CB <= bus_DB_in(5 downto 0);
                else
                    buffer_CB <= cells(cell_index);
                end if;
                delay_1 <= buffer_out;
                delay_3 <= delay_2(5 downto 4);
            end if;
        end if;
    end process;

    bus_DB_out <= "11" & delay_2 when CB_DB = '1' else (others => '1');
    chroma_CC <= delay_1(3 downto 0);
    luma_LL <= delay_3;
end architecture rtl;
