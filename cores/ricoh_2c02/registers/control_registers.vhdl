library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief `$PPUCTRL` (PPUCTRL) and `$PPUMASK` (PPUMASK)
--! @details Each bit is a latch that's open while its register is written
--! (@ref Ricoh_2C02_Signal_W0, @ref Ricoh_2C02_Signal_W1), taking the bit
--! from @ref Ricoh_2C02_DB, and that @ref Ricoh_2C02_Signal_RC clears. Most
--! bits then pass through a second latch, which is only open while the
--! register isn't being written, so they only take effect once the write
--! ends. The rest go straight out, and change during the write:
--!
--! | Register | Bit | Signal | Second latch |
--! |---|---|---|---|
--! | `$PPUCTRL` | 0-1 | Name table: go to the scroll registers instead | |
--! | `$PPUCTRL` | 2 | @ref Ricoh_2C02_Signal_I_1_32 | yes |
--! | `$PPUCTRL` | 3 | @ref Ricoh_2C02_Signal_OBSEL | yes |
--! | `$PPUCTRL` | 4 | @ref Ricoh_2C02_Signal_BGSEL | yes |
--! | `$PPUCTRL` | 5 | @ref Ricoh_2C02_Signal_O_8_16 | yes |
--! | `$PPUCTRL` | 6 | @ref Ricoh_2C02_Signal_EXT_SELECT (inverted) | no |
--! | `$PPUCTRL` | 7 | @ref Ricoh_2C02_Signal_VBL | no |
--! | `$PPUMASK` | 0 | @ref Ricoh_2C02_Signal_BnW | no |
--! | `$PPUMASK` | 1 | @ref Ricoh_2C02_Signal_BGCLIP (inverted) | yes |
--! | `$PPUMASK` | 2 | @ref Ricoh_2C02_Signal_OBCLIP (inverted) | yes |
--! | `$PPUMASK` | 3 | @ref Ricoh_2C02_Signal_BGE | yes |
--! | `$PPUMASK` | 4 | @ref Ricoh_2C02_Signal_OBE | yes |
--! | `$PPUMASK` | 5 | @ref Ricoh_2C02_Signal_TR | yes |
--! | `$PPUMASK` | 6 | @ref Ricoh_2C02_Signal_TG | yes |
--! | `$PPUMASK` | 7 | @ref Ricoh_2C02_Signal_TB | no |
--!
--! @ref Ricoh_2C02_Signal_BLACK is high while neither the background nor the
--! sprites are enabled.
--!
--! The die keeps the pattern table selects inverted (its `OBSEL` and `BGSEL`
--! are the bits' complements). The ports here carry the bits themselves.
--!
--! The latches are sampled on the @ref metaclock while their enable is high.
entity control_registers is
    port(
        --! @ref Ricoh_2C02_Signal_W0
        write_W0: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_W1
        write_W1: in std_ulogic;
        --! @ref Ricoh_2C02_DB "DB"
        bus_DB_in: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_RC
        register_clear_RC: in std_ulogic;

        --! @ref Ricoh_2C02_Signal_I_1_32
        increment_32_I_1_32: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBSEL
        sprite_table_OBSEL: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_BGSEL
        background_table_BGSEL: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_O_8_16
        sprite_size_O_8_16: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_EXT_SELECT
        ext_select_EXT_SELECT: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_VBL
        enable_nmi_VBL: out std_ulogic;

        --! @ref Ricoh_2C02_Signal_BnW
        grayscale_BnW: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_BGCLIP
        clip_background_BGCLIP: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBCLIP
        clip_objects_OBCLIP: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_BGE
        background_enable_BGE: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBE
        objects_enable_OBE: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_BLACK
        black_BLACK: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_TR
        tint_red_TR: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_TG
        tint_green_TG: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_TB
        tint_blue_TB: out std_ulogic;

        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity control_registers;

architecture rtl of control_registers is
    --! `$PPUCTRL` bits 2-7, as written. (Bits 0 and 1 aren't latched here.)
    signal ctrl0: std_ulogic_vector(7 downto 2) := (others => '0');
    --! `$PPUCTRL` bits 2-5, through the second latch
    signal ctrl0_out: std_ulogic_vector(5 downto 2) := (others => '0');
    --! `$PPUMASK`, as written
    signal ctrl1: std_ulogic_vector(7 downto 0) := (others => '0');
    --! `$PPUMASK` bits 1-6, through the second latch
    signal ctrl1_out: std_ulogic_vector(6 downto 1) := (others => '0');
begin
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if register_clear_RC = '1' then
                ctrl0 <= (others => '0');
            elsif write_W0 = '1' then
                ctrl0 <= bus_DB_in(7 downto 2);
            end if;
            if write_W0 = '0' then
                ctrl0_out <= ctrl0(5 downto 2);
            end if;

            if register_clear_RC = '1' then
                ctrl1 <= (others => '0');
            elsif write_W1 = '1' then
                ctrl1 <= bus_DB_in;
            end if;
            if write_W1 = '0' then
                ctrl1_out <= ctrl1(6 downto 1);
            end if;
        end if;
    end process;

    increment_32_I_1_32 <= ctrl0_out(2);
    sprite_table_OBSEL <= ctrl0_out(3);
    background_table_BGSEL <= ctrl0_out(4);
    sprite_size_O_8_16 <= ctrl0_out(5);
    ext_select_EXT_SELECT <= not ctrl0(6);
    enable_nmi_VBL <= ctrl0(7);

    grayscale_BnW <= ctrl1(0);
    clip_background_BGCLIP <= not ctrl1_out(1);
    clip_objects_OBCLIP <= not ctrl1_out(2);
    background_enable_BGE <= ctrl1_out(3);
    objects_enable_OBE <= ctrl1_out(4);
    black_BLACK <= not (ctrl1_out(3) or ctrl1_out(4));
    tint_red_TR <= ctrl1_out(5);
    tint_green_TG <= ctrl1_out(6);
    tint_blue_TB <= ctrl1(7);
end architecture rtl;
