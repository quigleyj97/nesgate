library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The pattern address register (PAR): the address of the pattern
--! bytes the PPU fetches for the background and the sprites
--! @details The pattern fetches on dots 5-8 of every 8 read a tile's row from
--! a pattern table. The address is built from:
--!
--! | Bits | Background | 8x8 sprites | 8x16 sprites |
--! |---|---|---|---|
--! | 0-2, the row | Fine Y (FVO) | OV0-2, flipped | OV0-2, flipped |
--! | 3 | H1': the low byte, then the high | H1' | H1' |
--! | 4 | Name table byte, bit 0 | Tile byte, bit 0 | OV3, flipped |
--! | 5-11 | Name table byte, bits 1-7 | Tile byte, bits 1-7 | Tile byte, bits 1-7 |
--! | 12, the table | BGSEL (`$PPUCTRL` bit 4) | OBSEL (`$PPUCTRL` bit 3) | Tile byte, bit 0 |
--! | 13 | 0 | 0 | 0 |
--!
--! @ref Ricoh_2C02_Signal_OBJ_READ picks the sprite column during the sprite
--! fetches (dots 257-320). OV is the sprite's row, the current line minus
--! its Y, from the sprite evaluation, and "flipped" means inverted when the
--! sprite is flipped vertically (attribute bit 7): this is where vertical
--! flips happen. For an 8x16 sprite, flipping OV3 also swaps its two tiles.
--!
--! **Latches.** The tile index comes in on @ref Ricoh_2C02_PD (the name
--! table byte, latched during each `/PCLK`) or on @ref Ricoh_2C02_OB (the
--! sprite's tile byte from the OAM buffer). Both are latched by `O`, a pulse
--! during the PCLK after the second dot of the name table fetch
--! (@ref Ricoh_2C02_Signal_F_NT with @ref Ricoh_2C02_Signal_H_DD "H0''"),
--! along with OV. The V. INV latch takes the vertical flip, OB bit 7, during
--! PCLK while the sprite's attribute byte is being read
--! (@ref Ricoh_2C02_Signal_OBJ_RD_ATTR). Then each address bit has an output
--! latch, open during `/PCLK`, which picks the background or the sprite
--! value. Bit 3 comes straight from H1'.
--!
--! The die keeps BGSEL and OBSEL inverted, and its address outputs, `/PAD`,
--! too; this entity's are all true.
--!
--! Every latch is sampled on the @ref metaclock while its enable is high.
entity pattern_address_register is
    port(
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_DD "H0''"
        h0_delayed_H0_DD: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_F_NT
        fetch_name_table_F_NT: in std_ulogic;
        --! The background pattern table, `$PPUCTRL` bit 4
        --! (@ref Ricoh_2C02_Signal_BGSEL)
        background_table_BGSEL: in std_ulogic;
        --! The 8x8 sprite pattern table, `$PPUCTRL` bit 3
        --! (@ref Ricoh_2C02_Signal_OBSEL)
        sprite_table_OBSEL: in std_ulogic;
        --! 8x16 sprites, `$PPUCTRL` bit 5 (@ref Ricoh_2C02_Signal_O_8_16)
        sprite_size_O_8_16: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBJ_READ
        object_read_OBJ_READ: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBJ_RD_ATTR
        object_read_attribute_OBJ_RD_ATTR: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_D "H1'"
        h1_delayed_H1_D: in std_ulogic;
        --! The sprite's row, the line minus its Y (@ref Ricoh_2C02_Signal_OV)
        sprite_row_OV: in std_ulogic_vector(3 downto 0);
        --! @ref Ricoh_2C02_Signal_FVO
        fine_v_FVO: in std_ulogic_vector(2 downto 0);
        --! @ref Ricoh_2C02_OB
        bus_OB_in: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_PD
        bus_PD_in: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_PAT_ADR
        pattern_address_PAT_ADR: out std_ulogic_vector(13 downto 0);
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity pattern_address_register;

architecture rtl of pattern_address_register is
    --! The name table fetch's second dot, latched during `/PCLK`
    signal fetched_name: std_ulogic := '0';
    --! `O`: loads the tile index and OV
    signal load_O: std_ulogic;
    --! PD, latched during each `/PCLK`
    signal pd_in: std_ulogic_vector(7 downto 0) := (others => '0');
    --! The name table byte and the sprite's tile byte, latched by `O`
    signal name_table: std_ulogic_vector(7 downto 0) := (others => '0');
    signal tile: std_ulogic_vector(7 downto 0) := (others => '0');
    --! OV, latched during each `/PCLK`, then by `O`
    signal row_in: std_ulogic_vector(3 downto 0) := (others => '0');
    signal row: std_ulogic_vector(3 downto 0) := (others => '0');
    --! The V. INV latch: the sprite is flipped vertically
    signal flip_VINV: std_ulogic := '0';
    --! The flipped row
    signal sprite_row: std_ulogic_vector(3 downto 0);
    --! The output latches, bits 0-2 and 4-12
    signal address: std_ulogic_vector(12 downto 0) := (others => '0');
begin
    load_O <= not fetched_name and not n_pclk;
    sprite_row <= row xor (row'range => flip_VINV);

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if n_pclk = '1' then
                fetched_name <= not (h0_delayed_H0_DD and fetch_name_table_F_NT);
                pd_in <= bus_PD_in;
                row_in <= sprite_row_OV;
            end if;

            if load_O = '1' then
                name_table <= pd_in;
                tile <= bus_OB_in;
                row <= row_in;
            end if;

            if n_pclk = '0' and object_read_attribute_OBJ_RD_ATTR = '1' then
                flip_VINV <= bus_OB_in(7);
            end if;

            if n_pclk = '1' then
                if object_read_OBJ_READ = '1' then
                    address(2 downto 0) <= sprite_row(2 downto 0);
                    if sprite_size_O_8_16 = '1' then
                        address(4) <= sprite_row(3);
                        address(12) <= tile(0);
                    else
                        address(4) <= tile(0);
                        address(12) <= sprite_table_OBSEL;
                    end if;
                    address(11 downto 5) <= tile(7 downto 1);
                else
                    address(2 downto 0) <= fine_v_FVO;
                    address(4) <= name_table(0);
                    address(11 downto 5) <= name_table(7 downto 1);
                    address(12) <= background_table_BGSEL;
                end if;
            end if;
        end if;
    end process;

    pattern_address_PAT_ADR <= '0' & address(12 downto 4) & h1_delayed_H1_D & address(2 downto 0);
end architecture rtl;
