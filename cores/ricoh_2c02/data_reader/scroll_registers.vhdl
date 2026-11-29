library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The scroll registers: `t` and `x`, the address and fine X scroll
--! the CPU sets up for the next frame or line
--! @details The CPU writes the scroll registers through `$PPUCTRL`, `$PPUSCROLL` and
--! `$PPUADDR`. NESdev calls them `t` (15 bits) and `x` (3 bits), and the die
--! splits them into five groups:
--!
--! | Group | Bits | `t` bits | `$PPUCTRL` | First `$PPUSCROLL` | Second `$PPUSCROLL` | First `$PPUADDR` | Second `$PPUADDR` |
--! |---|---|---|---|---|---|---|---|
--! | FH | 3 | (`x`) | | D0-D2 | | | |
--! | TH | 5 | 0-4 | | D3-D7 | | | D0-D4 |
--! | TV | 5 | 5-9 | | | D3-D7 | TV3-TV4: D0-D1 | TV0-TV2: D5-D7 |
--! | NTH, NTV | 2 | 10-11 | D0-D1 | | | D2-D3 | |
--! | FV | 3 | 12-14 | | | D0-D2 | FV0-FV1: D4-D5, FV2: 0 | |
--!
--! The first `$PPUADDR` write clears FV2 (`t` bit 14) rather than taking D6,
--! since the PPU's address space is only 14 bits wide.
--!
--! Each bit is a latch that's open while the CPU accesses any register
--! (`/CS` low). Its input is a dynamic node, connected to a data bus bit by
--! a pass transistor for each write that sets it. The node keeps the last
--! value written through it, so the latch only changes on a write that
--! drives it. This entity takes the write strobes already gated with `/CS`,
--! so a bit simply follows its data bus bit while one of its strobes is
--! high, and holds otherwise. The strobes are never high at once.
--!
--! While @ref Ricoh_2C02_Signal_RC is high, every bit reads zero, and writes
--! are lost: the latch's output is a NOR with RC, which also feeds back into
--! it when the write ends.
--!
--! The tile counters (@ref tile_counters) load `t` into `v`: the second
--! `$PPUADDR` write copies all of it, and rendering copies the horizontal and
--! vertical parts at set dots. FH goes straight to the background shift
--! registers' fine X select (@ref background_color).
--!
--! Every latch is sampled on the @ref metaclock.
entity scroll_registers is
    port(
        --! @ref Ricoh_2C02_Signal_RC
        register_clear_RC: in std_ulogic;
        --! Writing `$PPUCTRL` (@ref Ricoh_2C02_Signal_W0)
        write_W0: in std_ulogic;
        --! The first write to `$PPUSCROLL` (@ref Ricoh_2C02_Signal_W5_1)
        write_W5_1: in std_ulogic;
        --! The second write to `$PPUSCROLL` (@ref Ricoh_2C02_Signal_W5_2)
        write_W5_2: in std_ulogic;
        --! The first write to `$PPUADDR` (@ref Ricoh_2C02_Signal_W6_1)
        write_W6_1: in std_ulogic;
        --! The second write to `$PPUADDR` (@ref Ricoh_2C02_Signal_W6_2)
        write_W6_2: in std_ulogic;
        --! @ref Ricoh_2C02_DB
        bus_DB_in: in std_ulogic_vector(7 downto 0);
        --! Fine X scroll, `x` (@ref Ricoh_2C02_Signal_FH)
        fine_h_FH: out std_ulogic_vector(2 downto 0);
        --! Fine Y scroll, `t` bits 12-14 (@ref Ricoh_2C02_Signal_FV)
        fine_v_FV: out std_ulogic_vector(2 downto 0);
        --! Horizontal name table, `t` bit 10 (@ref Ricoh_2C02_Signal_NTH)
        name_table_h_NTH: out std_ulogic;
        --! Vertical name table, `t` bit 11 (@ref Ricoh_2C02_Signal_NTV)
        name_table_v_NTV: out std_ulogic;
        --! Coarse Y scroll, `t` bits 5-9 (@ref Ricoh_2C02_Signal_TV)
        tile_v_TV: out std_ulogic_vector(4 downto 0);
        --! Coarse X scroll, `t` bits 0-4 (@ref Ricoh_2C02_Signal_TH)
        tile_h_TH: out std_ulogic_vector(4 downto 0);
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity scroll_registers;

architecture rtl of scroll_registers is
    signal fine_h: std_ulogic_vector(2 downto 0) := (others => '0');
    signal fine_v: std_ulogic_vector(2 downto 0) := (others => '0');
    signal name_table_h: std_ulogic := '0';
    signal name_table_v: std_ulogic := '0';
    signal tile_v: std_ulogic_vector(4 downto 0) := (others => '0');
    signal tile_h: std_ulogic_vector(4 downto 0) := (others => '0');
begin
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if register_clear_RC = '1' then
                fine_h <= (others => '0');
                fine_v <= (others => '0');
                name_table_h <= '0';
                name_table_v <= '0';
                tile_v <= (others => '0');
                tile_h <= (others => '0');
            else
                -- Fine H
                if write_W5_1 = '1' then
                    fine_h <= bus_DB_in(2 downto 0);
                end if;

                -- Fine V
                if write_W5_2 = '1' then
                    fine_v <= bus_DB_in(2 downto 0);
                elsif write_W6_1 = '1' then
                    fine_v <= '0' & bus_DB_in(5 downto 4);
                end if;

                -- Name table select
                if write_W0 = '1' then
                    name_table_h <= bus_DB_in(0);
                    name_table_v <= bus_DB_in(1);
                elsif write_W6_1 = '1' then
                    name_table_h <= bus_DB_in(2);
                    name_table_v <= bus_DB_in(3);
                end if;

                -- Tile V: bits 0-2 and bits 3-4 have different sources
                if write_W5_2 = '1' then
                    tile_v <= bus_DB_in(7 downto 3);
                elsif write_W6_1 = '1' then
                    tile_v(4 downto 3) <= bus_DB_in(1 downto 0);
                elsif write_W6_2 = '1' then
                    tile_v(2 downto 0) <= bus_DB_in(7 downto 5);
                end if;

                -- Tile H
                if write_W5_1 = '1' then
                    tile_h <= bus_DB_in(7 downto 3);
                elsif write_W6_2 = '1' then
                    tile_h <= bus_DB_in(4 downto 0);
                end if;
            end if;
        end if;
    end process;

    fine_h_FH <= fine_h;
    fine_v_FV <= fine_v;
    name_table_h_NTH <= name_table_h;
    name_table_v_NTV <= name_table_v;
    tile_v_TV <= tile_v;
    tile_h_TH <= tile_h;
end architecture rtl;
