library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The 2C02's sprite logic: the @ref oam, @ref sprite_evaluation and
--! @ref object_fifo, wired together
--! @details The three share the object bus (@ref Ricoh_2C02_OB), the OAM
--! address and the evaluation's control signals among themselves; this
--! entity wires those up, and ANDs their data bus drivers
--! (@ref Ricoh_2C02_DB). What's left are the timing generator's signals,
--! the register strobes, and the outputs to the pattern address register
--! (OB, @ref Ricoh_2C02_Signal_OV, @ref Ricoh_2C02_Signal_OBJ_RD_ATTR) and
--! to the picture multiplexer and sprite 0 hit logic.
entity sprite_unit is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_F_NT
        fetch_name_table_F_NT: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_S_EV
        start_eval_S_EV: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BLNK
        blank_BLNK: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_I_OAM2
        init_temp_I_OAM2: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_VIS
        visible_VIS: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBJ_READ
        object_read_OBJ_READ: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_EVAL
        eval_boundary_EVAL: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_Z_HPOS
        clear_hpos_Z_HPOS: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_RESCL
        clear_flags_RESCL: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_D "H0'"
        h0_delayed_H0_D: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_D "H2'"
        h2_delayed_H2_D: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_DD "H0''-H5''"
        h_delayed_H_DD: in std_ulogic_vector(5 downto 0);
        --! @ref Ricoh_2C02_Signal_W3 "W3"
        write_W3: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_W4 "W4"
        write_W4: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_R2 "R2"
        read_R2: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_R4 "R4"
        read_R4: in std_ulogic;
        --! @ref Ricoh_2C02_DB
        bus_DB_in: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_DB: `$PPUSTATUS` bit 5 and `$OAMDATA` reads, otherwise
        --! all ones
        bus_DB_out: out std_ulogic_vector(7 downto 0);
        --! The V counter's low 8 bits
        v_in: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_O_8_16 (`$PPUCTRL` bit 5)
        tall_sprites_O8_16: in std_ulogic;
        --! @ref Ricoh_2C02_PD
        pattern_data_PD: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_CLPO
        clip_sprites_CLPO: in std_ulogic;
        --! @ref Ricoh_2C02_OB
        object_bus_OB: out std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_OV
        row_OV: out std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_OBJ_RD_ATTR
        read_attribute_OBJ_RD_ATTR: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_ZCOL
        sprite_color_ZCOL: out std_ulogic_vector(3 downto 0);
        --! @ref Ricoh_2C02_Signal_ZPRIO
        sprite_in_front_ZPRIO: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_SPR0HIT
        sprite_zero_pixel_SPR0HIT: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_SPR0_EV
        sprite_zero_SPR0_EV: out std_ulogic;
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity sprite_unit;

architecture rtl of sprite_unit is
    component oam is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            oam_address_OAM: in std_ulogic_vector(7 downto 0);
            temp_oam_OAM8: in std_ulogic;
            blank_BLNK: in std_ulogic;
            sprite_overflow_SPR_OV: in std_ulogic;
            temp_full_OAMCTR2: in std_ulogic;
            h0_delayed_H0_DD: in std_ulogic;
            visible_VIS: in std_ulogic;
            init_temp_I_OAM2: in std_ulogic;
            write_W4: in std_ulogic;
            read_R4: in std_ulogic;
            bus_DB_in: in std_ulogic_vector(7 downto 0);
            bus_DB_out: out std_ulogic_vector(7 downto 0);
            object_bus_OB: out std_ulogic_vector(7 downto 0);
            oam_fetch_OFETCH: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;
    component sprite_evaluation is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            fetch_name_table_F_NT: in std_ulogic;
            start_eval_S_EV: in std_ulogic;
            blank_BLNK: in std_ulogic;
            init_temp_I_OAM2: in std_ulogic;
            visible_VIS: in std_ulogic;
            object_read_OBJ_READ: in std_ulogic;
            eval_boundary_EVAL: in std_ulogic;
            clear_flags_RESCL: in std_ulogic;
            h0_delayed_H0_D: in std_ulogic;
            h0_delayed_H0_DD: in std_ulogic;
            h2_delayed_H2_D: in std_ulogic;
            oam_fetch_OFETCH: in std_ulogic;
            write_W3: in std_ulogic;
            read_R2: in std_ulogic;
            bus_DB_in: in std_ulogic_vector(7 downto 0);
            bus_DB_out: out std_ulogic_vector(7 downto 0);
            object_bus_OB: in std_ulogic_vector(7 downto 0);
            v_in: in std_ulogic_vector(7 downto 0);
            tall_sprites_O8_16: in std_ulogic;
            oam_address_OAM: out std_ulogic_vector(7 downto 0);
            temp_oam_OAM8: out std_ulogic;
            temp_full_OAMCTR2: out std_ulogic;
            sprite_overflow_SPR_OV: out std_ulogic;
            row_OV: out std_ulogic_vector(7 downto 0);
            pattern_enable_PD_FIFO: out std_ulogic;
            sprite_zero_SPR0_EV: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;
    component object_fifo is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            object_read_OBJ_READ: in std_ulogic;
            h_delayed_H_DD: in std_ulogic_vector(5 downto 0);
            clear_hpos_Z_HPOS: in std_ulogic;
            visible_VIS: in std_ulogic;
            pattern_enable_PD_FIFO: in std_ulogic;
            pattern_data_PD: in std_ulogic_vector(7 downto 0);
            clip_sprites_CLPO: in std_ulogic;
            object_bus_OB: in std_ulogic_vector(7 downto 0);
            sprite_color_ZCOL: out std_ulogic_vector(3 downto 0);
            sprite_in_front_ZPRIO: out std_ulogic;
            sprite_zero_pixel_SPR0HIT: out std_ulogic;
            read_attribute_OBJ_RD_ATTR: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;

    signal object_bus: std_ulogic_vector(7 downto 0);
    signal oam_address: std_ulogic_vector(7 downto 0);
    signal temp_oam: std_ulogic;
    signal temp_full: std_ulogic;
    signal stopped: std_ulogic;
    signal oam_fetch: std_ulogic;
    signal pattern_enable: std_ulogic;
    signal oam_DB: std_ulogic_vector(7 downto 0);
    signal evaluation_DB: std_ulogic_vector(7 downto 0);
begin
    memory: oam port map(
        pclk => pclk,
        n_pclk => n_pclk,
        oam_address_OAM => oam_address,
        temp_oam_OAM8 => temp_oam,
        blank_BLNK => blank_BLNK,
        sprite_overflow_SPR_OV => stopped,
        temp_full_OAMCTR2 => temp_full,
        h0_delayed_H0_DD => h_delayed_H_DD(0),
        visible_VIS => visible_VIS,
        init_temp_I_OAM2 => init_temp_I_OAM2,
        write_W4 => write_W4,
        read_R4 => read_R4,
        bus_DB_in => bus_DB_in,
        bus_DB_out => oam_DB,
        object_bus_OB => object_bus,
        oam_fetch_OFETCH => oam_fetch,
        metaclock => metaclock
    );

    evaluation: sprite_evaluation port map(
        pclk => pclk,
        n_pclk => n_pclk,
        fetch_name_table_F_NT => fetch_name_table_F_NT,
        start_eval_S_EV => start_eval_S_EV,
        blank_BLNK => blank_BLNK,
        init_temp_I_OAM2 => init_temp_I_OAM2,
        visible_VIS => visible_VIS,
        object_read_OBJ_READ => object_read_OBJ_READ,
        eval_boundary_EVAL => eval_boundary_EVAL,
        clear_flags_RESCL => clear_flags_RESCL,
        h0_delayed_H0_D => h0_delayed_H0_D,
        h0_delayed_H0_DD => h_delayed_H_DD(0),
        h2_delayed_H2_D => h2_delayed_H2_D,
        oam_fetch_OFETCH => oam_fetch,
        write_W3 => write_W3,
        read_R2 => read_R2,
        bus_DB_in => bus_DB_in,
        bus_DB_out => evaluation_DB,
        object_bus_OB => object_bus,
        v_in => v_in,
        tall_sprites_O8_16 => tall_sprites_O8_16,
        oam_address_OAM => oam_address,
        temp_oam_OAM8 => temp_oam,
        temp_full_OAMCTR2 => temp_full,
        sprite_overflow_SPR_OV => stopped,
        row_OV => row_OV,
        pattern_enable_PD_FIFO => pattern_enable,
        sprite_zero_SPR0_EV => sprite_zero_SPR0_EV,
        metaclock => metaclock
    );

    fifo: object_fifo port map(
        pclk => pclk,
        n_pclk => n_pclk,
        object_read_OBJ_READ => object_read_OBJ_READ,
        h_delayed_H_DD => h_delayed_H_DD,
        clear_hpos_Z_HPOS => clear_hpos_Z_HPOS,
        visible_VIS => visible_VIS,
        pattern_enable_PD_FIFO => pattern_enable,
        pattern_data_PD => pattern_data_PD,
        clip_sprites_CLPO => clip_sprites_CLPO,
        object_bus_OB => object_bus,
        sprite_color_ZCOL => sprite_color_ZCOL,
        sprite_in_front_ZPRIO => sprite_in_front_ZPRIO,
        sprite_zero_pixel_SPR0HIT => sprite_zero_pixel_SPR0HIT,
        read_attribute_OBJ_RD_ATTR => read_attribute_OBJ_RD_ATTR,
        metaclock => metaclock
    );

    bus_DB_out <= oam_DB and evaluation_DB;
    object_bus_OB <= object_bus;
end architecture rtl;
