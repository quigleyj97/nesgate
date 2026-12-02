library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The PPU address multiplexer (PAMUX): picks the address the PPU puts
--! out on A0-A13
--! @details Each address bit is a multiplexer into a dynamic node, and an
--! output latch that takes the node during PCLK. The sources, in priority
--! order:
--!
--! 1. The data bus, on the low eight bits, during
--!    @ref Ricoh_2C02_Signal_DB_PAR: a `$PPUDATA` write puts its data out
--!    through the address latches, since AD0-AD7 carry both.
--! 2. The pattern address, `PAT_ADR` from the @ref pattern_address_register,
--!    while rendering and @ref Ricoh_2C02_Signal_H_D "H2'" is high: the
--!    pattern fetches on dots 5-8 of every 8.
--! 3. The attribute address, `AT_ADR` from the @ref tile_counters, during
--!    @ref Ricoh_2C02_Signal_F_AT.
--! 4. Otherwise the name table address, `NT_ADR`: the name table fetch while
--!    rendering, or `v` while blanking, for the CPU's `$PPUDATA` accesses.
--!
--! The control lines are PARR (the pattern address), PAH and PAL (the name
--! table address, for the high six and the low eight bits). PAL is also cut
--! by DB/PAR. One source is always selected, so the node is never left
--! floating.
--!
--! The die keeps the address inverted (`/PA0-13`) up to the pins. This
--! entity's output is true.
--!
--! The output latches are sampled on the @ref metaclock during PCLK.
entity ppu_address_multiplexer is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_D "H2'"
        h2_delayed_H2_D: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BLNK
        blank_BLNK: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_F_AT
        fetch_attribute_F_AT: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_DB_PAR
        data_to_address_DB_PAR: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_AT_ADR
        attribute_address_AT_ADR: in std_ulogic_vector(13 downto 0);
        --! @ref Ricoh_2C02_Signal_NT_ADR
        name_table_address_NT_ADR: in std_ulogic_vector(13 downto 0);
        --! @ref Ricoh_2C02_Signal_PAT_ADR
        pattern_address_PAT_ADR: in std_ulogic_vector(13 downto 0);
        --! @ref Ricoh_2C02_DB
        bus_DB_in: in std_ulogic_vector(7 downto 0);
        --! The address for A0-A13 (@ref Ricoh_2C02_Signal_PA)
        address_PA: out std_ulogic_vector(13 downto 0);
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity ppu_address_multiplexer;

architecture rtl of ppu_address_multiplexer is
    signal pattern_PARR: std_ulogic;
    signal name_table_high_PAH: std_ulogic;
    signal name_table_low_PAL: std_ulogic;
    --! The nodes the multiplexers drive
    signal selected: std_ulogic_vector(13 downto 0);
    signal address: std_ulogic_vector(13 downto 0) := (others => '0');
begin
    pattern_PARR <= h2_delayed_H2_D and not blank_BLNK;
    name_table_high_PAH <= not (pattern_PARR or fetch_attribute_F_AT);
    name_table_low_PAL <= name_table_high_PAH and not data_to_address_DB_PAR;

    nodes: process(data_to_address_DB_PAR, pattern_PARR, name_table_low_PAL, name_table_high_PAH,
        bus_DB_in, pattern_address_PAT_ADR, name_table_address_NT_ADR, attribute_address_AT_ADR)
    begin
        -- The low bits, which can also take the data bus
        for i in 0 to 7 loop
            if data_to_address_DB_PAR = '1' then
                selected(i) <= bus_DB_in(i);
            elsif pattern_PARR = '1' then
                selected(i) <= pattern_address_PAT_ADR(i);
            elsif name_table_low_PAL = '1' then
                selected(i) <= name_table_address_NT_ADR(i);
            else
                selected(i) <= attribute_address_AT_ADR(i);
            end if;
        end loop;
        for i in 8 to 13 loop
            if pattern_PARR = '1' then
                selected(i) <= pattern_address_PAT_ADR(i);
            elsif name_table_high_PAH = '1' then
                selected(i) <= name_table_address_NT_ADR(i);
            else
                selected(i) <= attribute_address_AT_ADR(i);
            end if;
        end loop;
    end process;

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if pclk = '1' then
                address <= selected;
            end if;
        end if;
    end process;

    address_PA <= address;
end architecture rtl;
