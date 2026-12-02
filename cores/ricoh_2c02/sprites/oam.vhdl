library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

--! @file
--! @brief Object attribute memory (OAM), its buffer, and `$OAMDATA`
--! @details The OAM holds 64 sprites of 4 bytes each, plus the 32-byte temp
--! OAM that sprite evaluation copies the next line's sprites into. The
--! @ref sprite_evaluation addresses both (@ref Ricoh_2C02_Signal_OAM8
--! selects the temp OAM), and every byte read or written goes through the OAM
--! buffer, whose output is the object bus (@ref Ricoh_2C02_OB).
--!
--! **Cell arrays.** The main OAM is 8 columns (address bits 0-2) by 32 rows
--! (bits 3-7), and the temp OAM is a ninth column, addressed by the row
--! alone. A row is only selected while `/PCLK` is high, so the arrays are
--! only read or written then. The die leaves out bits 2-4 of columns 2 and
--! 6, the sprites' attribute bytes, which don't use them: those bits read as
--! 0. On the die the cells are dynamic and lose their contents if they aren't
--! refreshed (OAM decay), which isn't modeled. The arrays are modeled as
--! memories the FPGA can infer RAM from.
--!
--! **OAM buffer.** Each bit has:
--!
--! - A sense amplifier, which reads the bit line during `/PCLK`, and is
--!   precharged during PCLK.
--! - The OB flip-flop, which takes the sense amplifier's output during
--!   `/PCLK` and holds it during PCLK. While the temp OAM is being cleared
--!   (@ref Ricoh_2C02_Signal_I_OAM2) it's forced to one instead, so the
--!   copies write `$FF`.
--! - The `$OAMDATA` read latch, open during PCLK, which is what a `$OAMDATA` read
--!   puts on the data bus (@ref Ricoh_2C02_DB).
--! - The output latch, which holds the byte to write. It follows the data bus
--!   while rendering is off (@ref Ricoh_2C02_Signal_BLNK), and takes OB
--!   during PCLK while it's on, which is how evaluation copies a byte from
--!   the main OAM to the temp OAM. While a cell is written its bit line
--!   carries the output latch, so OB reads back the byte written.
--!
--! **Control.** A cell is written during `/PCLK` while either:
--!
--! - @ref Ricoh_2C02_Signal_OFETCH is high, after a `$OAMDATA` write, or
--! - sprite evaluation is copying to the temp OAM: on every other dot of a
--!   visible part of a line (@ref Ricoh_2C02_Signal_VIS, with H0'' high),
--!   unless the temp OAM is full (@ref Ricoh_2C02_Signal_OAMCTR2) or
--!   evaluation has stopped (@ref Ricoh_2C02_Signal_SPR_OV).
--!
--! A `$OAMDATA` write sets a flip-flop, which, once the write is over, starts a
--! chain of four latches, one per phase. OFETCH is high from the second of
--! them to the fourth: for one dot, from PCLK to PCLK. The byte written is
--! the one the output latch holds then, so it comes from the data bus a dot
--! or two after the CPU's write ended: the data bus has to keep it (see
--! @ref ricoh_2c02). The @ref sprite_evaluation increments the address after
--! the write. While rendering is on the output latch holds OB instead, so a
--! `$OAMDATA` write doesn't store the CPU's byte.
--!
--! Every latch is sampled on the @ref metaclock while its enable is high.
entity oam is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! The OAM address, from the @ref sprite_evaluation (the die's
        --! `/OAM0`-`/OAM7`, inverted). For the temp OAM, only bits 3-7 count.
        oam_address_OAM: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_OAM8: address the temp OAM
        temp_oam_OAM8: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BLNK
        blank_BLNK: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_SPR_OV
        sprite_overflow_SPR_OV: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OAMCTR2
        temp_full_OAMCTR2: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_DD "H0''"
        h0_delayed_H0_DD: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_VIS
        visible_VIS: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_I_OAM2
        init_temp_I_OAM2: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_W4 "W4": the CPU is writing `$OAMDATA`
        write_W4: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_R4 "R4": the CPU is reading `$OAMDATA`
        read_R4: in std_ulogic;
        --! @ref Ricoh_2C02_DB
        bus_DB_in: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_DB: the `$OAMDATA` read latch during a `$OAMDATA` read,
        --! otherwise all ones
        bus_DB_out: out std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_OB
        object_bus_OB: out std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_OFETCH
        oam_fetch_OFETCH: out std_ulogic;
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity oam;

architecture rtl of oam is
    type main_cells_t is array(0 to 255) of std_ulogic_vector(7 downto 0);
    type temp_cells_t is array(0 to 31) of std_ulogic_vector(7 downto 0);
    --! The main OAM's cells, by address
    signal main_cells: main_cells_t := (others => (others => '0'));
    --! The temp OAM's cells, by row (address bits 3-7)
    signal temp_cells: temp_cells_t := (others => (others => '1'));

    --! The bit lines' value: the addressed byte, or the output latch while
    --! it's being written
    signal bit_lines: std_ulogic_vector(7 downto 0);
    --! The addressed byte
    signal cell_value: std_ulogic_vector(7 downto 0);
    --! The OB flip-flops
    signal object_bus: std_ulogic_vector(7 downto 0) := (others => '1');
    --! The `$OAMDATA` read latches
    signal read_latch: std_ulogic_vector(7 downto 0) := (others => '1');
    --! The output latches: the byte to write
    signal output_latch: std_ulogic_vector(7 downto 0) := (others => '1');
    --! Write the output latch into the addressed cell (the die's `/WE`,
    --! inverted)
    signal write_enable: std_ulogic;
    --! Evaluation is copying a byte to the temp OAM
    signal copy_write: std_ulogic;

    -- OAM buffer control, named as on the die
    --! The `$OAMDATA` write flip-flop (`n3`): set by a write, cleared by the
    --! latch chain once the write has been carried out
    signal write_pending: std_ulogic := '0';
    signal n2: std_ulogic;
    signal n8: std_ulogic;
    --! Takes `n8` during PCLK
    signal n7: std_ulogic := '0';
    --! The latch chain: open during `/PCLK`, PCLK, `/PCLK`, PCLK
    signal latch1: std_ulogic := '0';
    signal n12: std_ulogic := '1';
    signal n4: std_ulogic := '0';
    signal n11: std_ulogic := '0';
    signal oam_fetch: std_ulogic;
begin
    cell_read: process(main_cells, temp_cells, oam_address_OAM, temp_oam_OAM8)
        variable value: std_ulogic_vector(7 downto 0);
    begin
        if temp_oam_OAM8 = '1' then
            value := temp_cells(to_integer(unsigned(oam_address_OAM(7 downto 3))));
        else
            value := main_cells(to_integer(unsigned(oam_address_OAM)));
            -- Columns 2 and 6 have no cells for bits 2-4
            if oam_address_OAM(1 downto 0) = "10" then
                value(4 downto 2) := "000";
            end if;
        end if;
        cell_value <= value;
    end process;

    bit_lines <= output_latch when write_enable = '1' else cell_value;

    copy_write <= n_pclk and not blank_BLNK and not sprite_overflow_SPR_OV
        and h0_delayed_H0_DD and not temp_full_OAMCTR2 and visible_VIS;
    write_enable <= oam_fetch or copy_write;

    n2 <= write_W4 nor write_pending;
    n8 <= write_W4 nor n2;
    oam_fetch <= n11 nor n12;

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            -- The cells are only selected during /PCLK
            if n_pclk = '1' and write_enable = '1' then
                if temp_oam_OAM8 = '1' then
                    temp_cells(to_integer(unsigned(oam_address_OAM(7 downto 3)))) <= output_latch;
                else
                    main_cells(to_integer(unsigned(oam_address_OAM))) <= output_latch;
                end if;
            end if;

            if n_pclk = '1' then
                object_bus <= bit_lines or (7 downto 0 => init_temp_I_OAM2);
            end if;
            if pclk = '1' then
                read_latch <= object_bus;
            end if;
            if blank_BLNK = '1' then
                output_latch <= bus_DB_in;
            elsif pclk = '1' then
                output_latch <= object_bus;
            end if;

            -- The write flip-flop, two cross-coupled NOR gates
            write_pending <= n2 nor n4;
            if pclk = '1' then
                n7 <= n8;
                n12 <= not latch1;
                n11 <= n4;
            end if;
            if n_pclk = '1' then
                latch1 <= n7;
                n4 <= not n12;
            end if;
        end if;
    end process;

    bus_DB_out <= read_latch when read_R4 = '1' else (others => '1');
    object_bus_OB <= object_bus;
    oam_fetch_OFETCH <= oam_fetch;
end architecture rtl;
