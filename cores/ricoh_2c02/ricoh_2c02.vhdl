library ieee;
use ieee.std_logic_1164.all;

--! @file ricoh_2c02.vhdl
--! @brief The Ricoh 2C02, the PPU of the NTSC NES and Famicom
--! @details This entity wires the PPU's parts together:
--!
--! - The @ref pixel_clock divides `CLK` into the pixel clock
--!   (@ref Ricoh_2C02_clocks), and @ref frame_timing counts dots and lines
--!   and makes the control signals for each.
--! - The @ref ppu_register_decoder turns CPU accesses into strobes for
--!   `$PPUCTRL`-`$PPUDATA`, the @ref control_registers hold `$PPUCTRL` and `$PPUMASK`,
--!   and the @ref vblank_interrupt keeps the VBlank flag and drives `/INT`.
--! - The @ref sprite_unit holds the OAM, evaluates the sprites on each line,
--!   and shifts their pixels out.
--! - The @ref scroll_registers, @ref tile_counters,
--!   @ref pattern_address_register, @ref ppu_address_multiplexer and
--!   @ref background_color fetch the background and shift its pixels out.
--! - The @ref vram_controller and @ref read_buffer run `$PPUDATA` and the
--!   VRAM pins.
--! - The @ref picture_multiplexer picks the background or sprite pixel, the
--!   @ref sprite_zero_hit keeps the sprite 0 hit flag, the @ref color_ram
--!   looks the colour up, and the @ref video_generator makes the composite
--!   signal's levels.
--!
--! **Reset.** `/RES` sets the reset flip-flop, which is cleared by
--! @ref Ricoh_2C02_Signal_RESCL at the start of the pre-render line. While
--! it's set (@ref Ricoh_2C02_Signal_RC), `$PPUCTRL`, `$PPUMASK`, the scroll
--! registers, the write toggle and the read buffer are held clear, and
--! writes to them are ignored. It powers up set.
--!
--! **Data bus.** The internal data bus (@ref Ricoh_2C02_DB) connects the
--! data pins and every register. Each driver has its own signal, all ones
--! when released, and the bus is their AND, as in the 6502's datapath. Bits
--! nothing drives keep the bus's last value, like the real bus's charge: the
--! PPU's open bus. That's a keeper latch, sampled every metaclock, which
--! fills in the bits no access drives. Several parts read the bus dots after
--! the CPU's access has ended (`$OAMDATA` and `$PPUDATA` writes), so they rely on
--! it. The real bus's charge decays after a while, which isn't modeled.
--!
--! **Pins.** There are no tri-states, so each bidirectional pin is split in
--! two, like the 6502's data pins: `data_in`/`data_out`, `address_data_in`/
--! `address_data_out` (AD0-AD7) and `ext_in`/`ext_out` (EXT0-EXT3). An
--! output the PPU isn't driving is all ones, and the board is expected to
--! resolve each pin as the AND of everything driving it. `/INT` is open
--! drain: one is released.
--!
--! **Video.** The DAC is analog, so the video comes out as the DAC level
--! selected every half `CLK` (see @ref video_generator), plus the colour of
--! each dot for a digital converter.
entity ricoh_2c02 is
    port(
        --! @ref metaclock: at least two cycles per `CLK` cycle
        metaclock: in std_ulogic;
        --! @ref Ricoh_2C02_CLK "CLK", the master clock pin
        clock_CLK: in std_ulogic;
        --! The `/RES` pin (@ref Ricoh_2C02_Signal_RES, active low)
        reset_pin_n_RES: in std_ulogic;
        --! The R/W pin
        read_not_write_R_NOT_W: in std_ulogic;
        --! The RS0-RS2 pins: the register, `$PPUCTRL`-`$PPUDATA`
        register_select_RS: in std_ulogic_vector(2 downto 0);
        --! The `/CS` pin (@ref Ricoh_2C02_Signal_CS, active low)
        chip_select_pin_n_CS: in std_ulogic;
        --! The D0-D7 pins, as driven by the CPU
        data_in: in std_ulogic_vector(7 downto 0);
        --! The D0-D7 pins, as driven by the PPU: the register read while R/W
        --! is high and `/CS` low, all ones otherwise
        data_out: out std_ulogic_vector(7 downto 0);
        --! The `/INT` pin (@ref Ricoh_2C02_Signal_INT), open drain: low to
        --! interrupt, one when released
        interrupt_pin_n_INT: out std_ulogic;
        --! The ALE pin (@ref Ricoh_2C02_Signal_ALE)
        address_latch_enable_ALE: out std_ulogic;
        --! The AD0-AD7 pins, as the board resolves them: the PPU's
        --! @ref Ricoh_2C02_PD
        address_data_in: in std_ulogic_vector(7 downto 0);
        --! The AD0-AD7 pins, as driven by the PPU: the low address, or the
        --! byte a `$PPUDATA` write stores, except while reading (all ones)
        address_data_out: out std_ulogic_vector(7 downto 0);
        --! The A8-A13 pins
        address_high: out std_ulogic_vector(5 downto 0);
        --! The `/RD` pin (@ref Ricoh_2C02_Signal_VRAM_RD, active low)
        read_pin_n_RD: out std_ulogic;
        --! The `/WR` pin (@ref Ricoh_2C02_Signal_VRAM_WR, active low)
        write_pin_n_WR: out std_ulogic;
        --! The EXT0-EXT3 pins, as the board resolves them. Read as the
        --! backdrop colour in slave mode (@ref Ricoh_2C02_Signal_EXT_SELECT).
        ext_in: in std_ulogic_vector(3 downto 0);
        --! The EXT0-EXT3 pins, as driven by the PPU: each dot's colour in
        --! master mode, all ones in slave mode
        ext_out: out std_ulogic_vector(3 downto 0);
        --! @ref Ricoh_2C02_Signal_L: the DAC level, one line per ladder tap
        dac_level_L: out std_ulogic_vector(9 downto 0);
        --! @ref Ricoh_2C02_Signal_TINT: the level is attenuated (emphasis)
        tint_TINT: out std_ulogic;
        --! The colour of the dot being output, for a digital converter: luma
        --! in bits 4-5, chroma in 0-3. Not on the die.
        pixel_color: out std_ulogic_vector(5 downto 0);
        --! `POUT`: the dot shows `pixel_color` (not blanking, `$xE` or `$xF`)
        pixel_POUT: out std_ulogic
    );
end entity ricoh_2c02;

architecture rtl of ricoh_2c02 is
    -- #region Components
    component pixel_clock is
        port(
            clock_CLK: in std_ulogic;
            reset_RES: in std_ulogic;
            pclk: out std_ulogic;
            n_pclk: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;
    component frame_timing is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            reset_RES: in std_ulogic;
            clip_objects_OBCLIP: in std_ulogic;
            clip_background_BGCLIP: in std_ulogic;
            black_BLACK: in std_ulogic;
            h_out: out std_ulogic_vector(8 downto 0);
            v_out: out std_ulogic_vector(8 downto 0);
            h0_delayed_H0_D: out std_ulogic;
            h1_delayed_H1_D: out std_ulogic;
            h2_delayed_H2_D: out std_ulogic;
            h_delayed_H_DD: out std_ulogic_vector(5 downto 0);
            start_evaluation_S_EV: out std_ulogic;
            clip_objects_CLIP_O: out std_ulogic;
            clip_background_CLIP_B: out std_ulogic;
            clear_hpos_Z_HPOS: out std_ulogic;
            evaluation_EVAL: out std_ulogic;
            end_evaluation_E_EV: out std_ulogic;
            init_oam2_I_OAM2: out std_ulogic;
            object_read_OBJ_READ: out std_ulogic;
            visible_VIS: out std_ulogic;
            fetch_name_table_F_NT: out std_ulogic;
            fetch_tile_b_F_TB: out std_ulogic;
            fetch_tile_a_F_TA: out std_ulogic;
            fetch_region_FO: out std_ulogic;
            fetch_attribute_F_AT: out std_ulogic;
            scroll_copy_SC_CNT: out std_ulogic;
            burst_BURST: out std_ulogic;
            sync_SYNC: out std_ulogic;
            picture_PICTURE: out std_ulogic;
            vblank_clear_RESCL: out std_ulogic;
            vblank_VB: out std_ulogic;
            blank_BLNK: out std_ulogic;
            vblank_set_VSET: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;
    component vblank_interrupt is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            vblank_set_VSET: in std_ulogic;
            vblank_clear_RESCL: in std_ulogic;
            enable_nmi_VBL: in std_ulogic;
            read_R2: in std_ulogic;
            interrupt_INT: out std_ulogic;
            bus_DB_out: out std_ulogic_vector(7 downto 0);
            metaclock: in std_ulogic
        );
    end component;
    component ppu_register_decoder is
        port(
            register_select_RS: in std_ulogic_vector(2 downto 0);
            read_not_write_R_NOT_W: in std_ulogic;
            chip_select_CS: in std_ulogic;
            register_clear_RC: in std_ulogic;
            cpu_read_RD: out std_ulogic;
            cpu_write_WR: out std_ulogic;
            write_W0: out std_ulogic;
            write_W1: out std_ulogic;
            read_R2: out std_ulogic;
            write_W3: out std_ulogic;
            write_W4: out std_ulogic;
            read_R4: out std_ulogic;
            write_W5_1: out std_ulogic;
            write_W5_2: out std_ulogic;
            write_W6_1: out std_ulogic;
            write_W6_2: out std_ulogic;
            write_W7: out std_ulogic;
            read_R7: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;
    component control_registers is
        port(
            write_W0: in std_ulogic;
            write_W1: in std_ulogic;
            bus_DB_in: in std_ulogic_vector(7 downto 0);
            register_clear_RC: in std_ulogic;
            increment_32_I_1_32: out std_ulogic;
            sprite_table_OBSEL: out std_ulogic;
            background_table_BGSEL: out std_ulogic;
            sprite_size_O_8_16: out std_ulogic;
            ext_select_EXT_SELECT: out std_ulogic;
            enable_nmi_VBL: out std_ulogic;
            grayscale_BnW: out std_ulogic;
            clip_background_BGCLIP: out std_ulogic;
            clip_objects_OBCLIP: out std_ulogic;
            background_enable_BGE: out std_ulogic;
            objects_enable_OBE: out std_ulogic;
            black_BLACK: out std_ulogic;
            tint_red_TR: out std_ulogic;
            tint_green_TG: out std_ulogic;
            tint_blue_TB: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;
    component clipper is
        port(
            n_pclk: in std_ulogic;
            visible_VIS: in std_ulogic;
            clip_background_CLIP_B: in std_ulogic;
            clip_objects_CLIP_O: in std_ulogic;
            background_enable_BGE: in std_ulogic;
            objects_enable_OBE: in std_ulogic;
            clip_background_CLPB: out std_ulogic;
            clip_objects_CLPO: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;
    component sprite_unit is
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
            clear_hpos_Z_HPOS: in std_ulogic;
            clear_flags_RESCL: in std_ulogic;
            h0_delayed_H0_D: in std_ulogic;
            h2_delayed_H2_D: in std_ulogic;
            h_delayed_H_DD: in std_ulogic_vector(5 downto 0);
            write_W3: in std_ulogic;
            write_W4: in std_ulogic;
            read_R2: in std_ulogic;
            read_R4: in std_ulogic;
            bus_DB_in: in std_ulogic_vector(7 downto 0);
            bus_DB_out: out std_ulogic_vector(7 downto 0);
            v_in: in std_ulogic_vector(7 downto 0);
            tall_sprites_O8_16: in std_ulogic;
            pattern_data_PD: in std_ulogic_vector(7 downto 0);
            clip_sprites_CLPO: in std_ulogic;
            object_bus_OB: out std_ulogic_vector(7 downto 0);
            row_OV: out std_ulogic_vector(7 downto 0);
            read_attribute_OBJ_RD_ATTR: out std_ulogic;
            sprite_color_ZCOL: out std_ulogic_vector(3 downto 0);
            sprite_in_front_ZPRIO: out std_ulogic;
            sprite_zero_pixel_SPR0HIT: out std_ulogic;
            sprite_zero_SPR0_EV: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;
    component scroll_registers is
        port(
            register_clear_RC: in std_ulogic;
            write_W0: in std_ulogic;
            write_W5_1: in std_ulogic;
            write_W5_2: in std_ulogic;
            write_W6_1: in std_ulogic;
            write_W6_2: in std_ulogic;
            bus_DB_in: in std_ulogic_vector(7 downto 0);
            fine_h_FH: out std_ulogic_vector(2 downto 0);
            fine_v_FV: out std_ulogic_vector(2 downto 0);
            name_table_h_NTH: out std_ulogic;
            name_table_v_NTV: out std_ulogic;
            tile_v_TV: out std_ulogic_vector(4 downto 0);
            tile_h_TH: out std_ulogic_vector(4 downto 0);
            metaclock: in std_ulogic
        );
    end component;
    component tile_counters is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            write_W6_2: in std_ulogic;
            scroll_counters_SC_CNT: in std_ulogic;
            vblank_clear_RESCL: in std_ulogic;
            end_evaluation_E_EV: in std_ulogic;
            tile_step_TSTEP: in std_ulogic;
            fetch_tile_b_F_TB: in std_ulogic;
            h0_delayed_H0_DD: in std_ulogic;
            blank_BLNK: in std_ulogic;
            increment_32_I_1_32: in std_ulogic;
            fine_v_FV: in std_ulogic_vector(2 downto 0);
            name_table_h_NTH: in std_ulogic;
            name_table_v_NTV: in std_ulogic;
            tile_v_TV: in std_ulogic_vector(4 downto 0);
            tile_h_TH: in std_ulogic_vector(4 downto 0);
            attribute_address_AT_ADR: out std_ulogic_vector(13 downto 0);
            name_table_address_NT_ADR: out std_ulogic_vector(13 downto 0);
            tile_h_THO: out std_ulogic_vector(4 downto 0);
            tile_v_TVO: out std_ulogic_vector(4 downto 0);
            fine_v_FVO: out std_ulogic_vector(2 downto 0);
            metaclock: in std_ulogic
        );
    end component;
    component pattern_address_register is
        port(
            n_pclk: in std_ulogic;
            h0_delayed_H0_DD: in std_ulogic;
            fetch_name_table_F_NT: in std_ulogic;
            background_table_BGSEL: in std_ulogic;
            sprite_table_OBSEL: in std_ulogic;
            sprite_size_O_8_16: in std_ulogic;
            object_read_OBJ_READ: in std_ulogic;
            object_read_attribute_OBJ_RD_ATTR: in std_ulogic;
            h1_delayed_H1_D: in std_ulogic;
            sprite_row_OV: in std_ulogic_vector(3 downto 0);
            fine_v_FVO: in std_ulogic_vector(2 downto 0);
            bus_OB_in: in std_ulogic_vector(7 downto 0);
            bus_PD_in: in std_ulogic_vector(7 downto 0);
            pattern_address_PAT_ADR: out std_ulogic_vector(13 downto 0);
            metaclock: in std_ulogic
        );
    end component;
    component ppu_address_multiplexer is
        port(
            pclk: in std_ulogic;
            h2_delayed_H2_D: in std_ulogic;
            blank_BLNK: in std_ulogic;
            fetch_attribute_F_AT: in std_ulogic;
            data_to_address_DB_PAR: in std_ulogic;
            attribute_address_AT_ADR: in std_ulogic_vector(13 downto 0);
            name_table_address_NT_ADR: in std_ulogic_vector(13 downto 0);
            pattern_address_PAT_ADR: in std_ulogic_vector(13 downto 0);
            bus_DB_in: in std_ulogic_vector(7 downto 0);
            address_PA: out std_ulogic_vector(13 downto 0);
            metaclock: in std_ulogic
        );
    end component;
    component background_color is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            h0_delayed_H0_DD: in std_ulogic;
            fetch_tile_a_F_TA: in std_ulogic;
            fetch_tile_b_F_TB: in std_ulogic;
            fetch_region_FO: in std_ulogic;
            fetch_attribute_F_AT: in std_ulogic;
            tile_h_THO: in std_ulogic_vector(4 downto 0);
            tile_v_TVO: in std_ulogic_vector(4 downto 0);
            fine_h_FH: in std_ulogic_vector(2 downto 0);
            bus_PD_in: in std_ulogic_vector(7 downto 0);
            clip_background_CLPB: in std_ulogic;
            background_color_BGC: out std_ulogic_vector(3 downto 0);
            metaclock: in std_ulogic
        );
    end component;
    component vram_controller is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            read_R7: in std_ulogic;
            write_W7: in std_ulogic;
            h0_delayed_H0_D: in std_ulogic;
            blank_BLNK: in std_ulogic;
            address_high_PA: in std_ulogic_vector(13 downto 8);
            address_latch_ALE: out std_ulogic;
            read_RD: out std_ulogic;
            write_WR: out std_ulogic;
            data_to_address_DB_PAR: out std_ulogic;
            data_to_read_buffer_PD_RB: out std_ulogic;
            tile_step_TSTEP: out std_ulogic;
            palette_access_TH_MUX: out std_ulogic;
            disconnect_read_buffer_XRB: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;
    component read_buffer is
        port(
            register_clear_RC: in std_ulogic;
            data_to_read_buffer_PD_RB: in std_ulogic;
            disconnect_read_buffer_XRB: in std_ulogic;
            bus_PD_in: in std_ulogic_vector(7 downto 0);
            bus_DB_out: out std_ulogic_vector(7 downto 0);
            metaclock: in std_ulogic
        );
    end component;
    component picture_multiplexer is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            background_color_BGC: in std_ulogic_vector(3 downto 0);
            sprite_color_ZCOL: in std_ulogic_vector(3 downto 0);
            sprite_priority_ZPRIO: in std_ulogic;
            ext_in_EXT_IN: in std_ulogic_vector(3 downto 0);
            tile_h_THO: in std_ulogic_vector(4 downto 0);
            direct_color_TH_MUX: in std_ulogic;
            palette_address_PAL: out std_ulogic_vector(4 downto 0);
            ext_out_EXT_OUT: out std_ulogic_vector(3 downto 0);
            metaclock: in std_ulogic
        );
    end component;
    component sprite_zero_hit is
        port(
            pclk: in std_ulogic;
            background_color_BGC: in std_ulogic_vector(1 downto 0);
            sprite_zero_opaque_SPR0HIT: in std_ulogic;
            sprite_zero_on_line_SPR0_EV: in std_ulogic;
            visible_VIS: in std_ulogic;
            vblank_clear_RESCL: in std_ulogic;
            read_R2: in std_ulogic;
            bus_DB_out: out std_ulogic_vector(7 downto 0);
            metaclock: in std_ulogic
        );
    end component;
    component color_ram is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            palette_address_PAL: in std_ulogic_vector(4 downto 0);
            read_R7: in std_ulogic;
            direct_color_TH_MUX: in std_ulogic;
            data_out_DB_PAR: in std_ulogic;
            picture_PICTURE: in std_ulogic;
            greyscale_BnW: in std_ulogic;
            bus_DB_in: in std_ulogic_vector(7 downto 0);
            bus_DB_out: out std_ulogic_vector(7 downto 0);
            chroma_CC: out std_ulogic_vector(3 downto 0);
            luma_LL: out std_ulogic_vector(1 downto 0);
            metaclock: in std_ulogic
        );
    end component;
    component video_generator is
        port(
            clock_CLK: in std_ulogic;
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            reset_RES: in std_ulogic;
            chroma_CC: in std_ulogic_vector(3 downto 0);
            luma_LL: in std_ulogic_vector(1 downto 0);
            picture_PICTURE: in std_ulogic;
            sync_SYNC: in std_ulogic;
            burst_BURST: in std_ulogic;
            emphasis_red_TR: in std_ulogic;
            emphasis_green_TG: in std_ulogic;
            emphasis_blue_TB: in std_ulogic;
            dac_level_L: out std_ulogic_vector(9 downto 0);
            tint_TINT: out std_ulogic;
            pixel_color: out std_ulogic_vector(5 downto 0);
            pixel_POUT: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;
    -- #endregion

    -- #region Clocks and reset
    signal pclk: std_ulogic;
    signal n_pclk: std_ulogic;
    --! @ref Ricoh_2C02_Signal_RES
    signal RES: std_ulogic;
    --! The reset flip-flop
    signal reset_flip_flop: std_ulogic := '1';
    --! @ref Ricoh_2C02_Signal_RC
    signal RC: std_ulogic;
    -- #endregion

    -- #region Registers
    --! @ref Ricoh_2C02_Signal_CS
    signal CS: std_ulogic;
    signal cpu_RD: std_ulogic;
    signal cpu_WR: std_ulogic;
    signal W0, W1, R2, W3, W4, R4, W5_1, W5_2, W6_1, W6_2, W7, R7: std_ulogic;
    signal I_1_32, OBSEL, BGSEL, O_8_16, EXT_SELECT, VBL: std_ulogic;
    signal BnW, BGCLIP, OBCLIP, BGE, OBE, BLACK, TR, TG, TB: std_ulogic;
    signal CLPB, CLPO: std_ulogic;
    --! @ref Ricoh_2C02_Signal_INT
    signal INT: std_ulogic;
    -- #endregion

    -- #region Timing
    --! The H counter: the dot
    signal h_counter: std_ulogic_vector(8 downto 0);
    --! The V counter: the line
    signal v_counter: std_ulogic_vector(8 downto 0);
    signal H0_D, H1_D, H2_D: std_ulogic;
    signal H_DD: std_ulogic_vector(5 downto 0);
    signal S_EV, CLIP_O, CLIP_B, Z_HPOS, EVAL, E_EV, I_OAM2, OBJ_READ: std_ulogic;
    signal VIS, F_NT, F_TB, F_TA, FO, F_AT, SC_CNT, BURST, SYNC: std_ulogic;
    signal PICTURE, RESCL, VB, BLNK, VSET: std_ulogic;
    -- #endregion

    -- #region Sprites
    --! @ref Ricoh_2C02_OB
    signal OB: std_ulogic_vector(7 downto 0);
    signal OV: std_ulogic_vector(7 downto 0);
    signal OBJ_RD_ATTR: std_ulogic;
    signal ZCOL: std_ulogic_vector(3 downto 0);
    signal ZPRIO, SPR0HIT, SPR0_EV: std_ulogic;
    -- #endregion

    -- #region Data reader and VRAM
    signal FH, FV, FVO: std_ulogic_vector(2 downto 0);
    signal NTH, NTV: std_ulogic;
    signal TV, TH, TVO, THO: std_ulogic_vector(4 downto 0);
    signal AT_ADR, NT_ADR, PAT_ADR: std_ulogic_vector(13 downto 0);
    --! The VRAM address
    signal PA: std_ulogic_vector(13 downto 0);
    signal BGC: std_ulogic_vector(3 downto 0);
    signal ALE, RD, WR, DB_PAR, PD_RB, TSTEP, TH_MUX, XRB: std_ulogic;
    --! @ref Ricoh_2C02_PD
    signal PD: std_ulogic_vector(7 downto 0);
    -- #endregion

    -- #region Video
    signal PAL: std_ulogic_vector(4 downto 0);
    --! The EXT pins as the multiplexer reads them (`EXT_IN`), and the
    --! colour it drives them with (`EXT_OUT`)
    signal ext_backdrop, ext_color: std_ulogic_vector(3 downto 0);
    --! The EXT pins' output latches
    signal ext_latch: std_ulogic_vector(3 downto 0) := (others => '1');
    signal CC: std_ulogic_vector(3 downto 0);
    signal LL: std_ulogic_vector(1 downto 0);
    -- #endregion

    -- #region Data bus
    --! Each driver of the data bus, all ones when released
    signal pins_DB, vblank_DB, sprite_DB, hit_DB, buffer_DB, palette_DB: std_ulogic_vector(7 downto 0);
    signal drivers_DB: std_ulogic_vector(7 downto 0);
    --! The bits the current access drives
    signal driven_DB: std_ulogic_vector(7 downto 0);
    --! The bus's last value, which the bits nothing drives keep
    signal keeper_DB: std_ulogic_vector(7 downto 0) := (others => '0');
    --! @ref Ricoh_2C02_DB
    signal bus_DB: std_ulogic_vector(7 downto 0);
    -- #endregion
begin
    -- #region Clocks and reset
    RES <= not reset_pin_n_RES;

    clock: pixel_clock port map(
        clock_CLK => clock_CLK,
        reset_RES => RES,
        pclk => pclk,
        n_pclk => n_pclk,
        metaclock => metaclock
    );

    --! The reset flip-flop: two cross-coupled NOR gates, set by `/RES` and
    --! cleared by RESCL
    reset_latch: process(metaclock)
    begin
        if rising_edge(metaclock) then
            if RES = '1' then
                reset_flip_flop <= '1';
            elsif RESCL = '1' then
                reset_flip_flop <= '0';
            end if;
        end if;
    end process;
    RC <= reset_flip_flop or RES;
    -- #endregion

    -- #region Timing
    timing: frame_timing port map(
        pclk => pclk,
        n_pclk => n_pclk,
        reset_RES => RES,
        clip_objects_OBCLIP => OBCLIP,
        clip_background_BGCLIP => BGCLIP,
        black_BLACK => BLACK,
        h_out => h_counter,
        v_out => v_counter,
        h0_delayed_H0_D => H0_D,
        h1_delayed_H1_D => H1_D,
        h2_delayed_H2_D => H2_D,
        h_delayed_H_DD => H_DD,
        start_evaluation_S_EV => S_EV,
        clip_objects_CLIP_O => CLIP_O,
        clip_background_CLIP_B => CLIP_B,
        clear_hpos_Z_HPOS => Z_HPOS,
        evaluation_EVAL => EVAL,
        end_evaluation_E_EV => E_EV,
        init_oam2_I_OAM2 => I_OAM2,
        object_read_OBJ_READ => OBJ_READ,
        visible_VIS => VIS,
        fetch_name_table_F_NT => F_NT,
        fetch_tile_b_F_TB => F_TB,
        fetch_tile_a_F_TA => F_TA,
        fetch_region_FO => FO,
        fetch_attribute_F_AT => F_AT,
        scroll_copy_SC_CNT => SC_CNT,
        burst_BURST => BURST,
        sync_SYNC => SYNC,
        picture_PICTURE => PICTURE,
        vblank_clear_RESCL => RESCL,
        vblank_VB => VB,
        blank_BLNK => BLNK,
        vblank_set_VSET => VSET,
        metaclock => metaclock
    );

    vblank: vblank_interrupt port map(
        pclk => pclk,
        n_pclk => n_pclk,
        vblank_set_VSET => VSET,
        vblank_clear_RESCL => RESCL,
        enable_nmi_VBL => VBL,
        read_R2 => R2,
        interrupt_INT => INT,
        bus_DB_out => vblank_DB,
        metaclock => metaclock
    );
    -- #endregion

    -- #region Registers
    CS <= not chip_select_pin_n_CS;

    decoder: ppu_register_decoder port map(
        register_select_RS => register_select_RS,
        read_not_write_R_NOT_W => read_not_write_R_NOT_W,
        chip_select_CS => CS,
        register_clear_RC => RC,
        cpu_read_RD => cpu_RD,
        cpu_write_WR => cpu_WR,
        write_W0 => W0,
        write_W1 => W1,
        read_R2 => R2,
        write_W3 => W3,
        write_W4 => W4,
        read_R4 => R4,
        write_W5_1 => W5_1,
        write_W5_2 => W5_2,
        write_W6_1 => W6_1,
        write_W6_2 => W6_2,
        write_W7 => W7,
        read_R7 => R7,
        metaclock => metaclock
    );

    control: control_registers port map(
        write_W0 => W0,
        write_W1 => W1,
        bus_DB_in => bus_DB,
        register_clear_RC => RC,
        increment_32_I_1_32 => I_1_32,
        sprite_table_OBSEL => OBSEL,
        background_table_BGSEL => BGSEL,
        sprite_size_O_8_16 => O_8_16,
        ext_select_EXT_SELECT => EXT_SELECT,
        enable_nmi_VBL => VBL,
        grayscale_BnW => BnW,
        clip_background_BGCLIP => BGCLIP,
        clip_objects_OBCLIP => OBCLIP,
        background_enable_BGE => BGE,
        objects_enable_OBE => OBE,
        black_BLACK => BLACK,
        tint_red_TR => TR,
        tint_green_TG => TG,
        tint_blue_TB => TB,
        metaclock => metaclock
    );

    clip: clipper port map(
        n_pclk => n_pclk,
        visible_VIS => VIS,
        clip_background_CLIP_B => CLIP_B,
        clip_objects_CLIP_O => CLIP_O,
        background_enable_BGE => BGE,
        objects_enable_OBE => OBE,
        clip_background_CLPB => CLPB,
        clip_objects_CLPO => CLPO,
        metaclock => metaclock
    );
    -- #endregion

    -- #region Sprites
    sprites: sprite_unit port map(
        pclk => pclk,
        n_pclk => n_pclk,
        fetch_name_table_F_NT => F_NT,
        start_eval_S_EV => S_EV,
        blank_BLNK => BLNK,
        init_temp_I_OAM2 => I_OAM2,
        visible_VIS => VIS,
        object_read_OBJ_READ => OBJ_READ,
        eval_boundary_EVAL => EVAL,
        clear_hpos_Z_HPOS => Z_HPOS,
        clear_flags_RESCL => RESCL,
        h0_delayed_H0_D => H0_D,
        h2_delayed_H2_D => H2_D,
        h_delayed_H_DD => H_DD,
        write_W3 => W3,
        write_W4 => W4,
        read_R2 => R2,
        read_R4 => R4,
        bus_DB_in => bus_DB,
        bus_DB_out => sprite_DB,
        v_in => v_counter(7 downto 0),
        tall_sprites_O8_16 => O_8_16,
        pattern_data_PD => PD,
        clip_sprites_CLPO => CLPO,
        object_bus_OB => OB,
        row_OV => OV,
        read_attribute_OBJ_RD_ATTR => OBJ_RD_ATTR,
        sprite_color_ZCOL => ZCOL,
        sprite_in_front_ZPRIO => ZPRIO,
        sprite_zero_pixel_SPR0HIT => SPR0HIT,
        sprite_zero_SPR0_EV => SPR0_EV,
        metaclock => metaclock
    );
    -- #endregion

    -- #region Data reader
    scroll: scroll_registers port map(
        register_clear_RC => RC,
        write_W0 => W0,
        write_W5_1 => W5_1,
        write_W5_2 => W5_2,
        write_W6_1 => W6_1,
        write_W6_2 => W6_2,
        bus_DB_in => bus_DB,
        fine_h_FH => FH,
        fine_v_FV => FV,
        name_table_h_NTH => NTH,
        name_table_v_NTV => NTV,
        tile_v_TV => TV,
        tile_h_TH => TH,
        metaclock => metaclock
    );

    counters: tile_counters port map(
        pclk => pclk,
        n_pclk => n_pclk,
        write_W6_2 => W6_2,
        scroll_counters_SC_CNT => SC_CNT,
        vblank_clear_RESCL => RESCL,
        end_evaluation_E_EV => E_EV,
        tile_step_TSTEP => TSTEP,
        fetch_tile_b_F_TB => F_TB,
        h0_delayed_H0_DD => H_DD(0),
        blank_BLNK => BLNK,
        increment_32_I_1_32 => I_1_32,
        fine_v_FV => FV,
        name_table_h_NTH => NTH,
        name_table_v_NTV => NTV,
        tile_v_TV => TV,
        tile_h_TH => TH,
        attribute_address_AT_ADR => AT_ADR,
        name_table_address_NT_ADR => NT_ADR,
        tile_h_THO => THO,
        tile_v_TVO => TVO,
        fine_v_FVO => FVO,
        metaclock => metaclock
    );

    pattern_address: pattern_address_register port map(
        n_pclk => n_pclk,
        h0_delayed_H0_DD => H_DD(0),
        fetch_name_table_F_NT => F_NT,
        background_table_BGSEL => BGSEL,
        sprite_table_OBSEL => OBSEL,
        sprite_size_O_8_16 => O_8_16,
        object_read_OBJ_READ => OBJ_READ,
        object_read_attribute_OBJ_RD_ATTR => OBJ_RD_ATTR,
        h1_delayed_H1_D => H1_D,
        sprite_row_OV => OV(3 downto 0),
        fine_v_FVO => FVO,
        bus_OB_in => OB,
        bus_PD_in => PD,
        pattern_address_PAT_ADR => PAT_ADR,
        metaclock => metaclock
    );

    address_mux: ppu_address_multiplexer port map(
        pclk => pclk,
        h2_delayed_H2_D => H2_D,
        blank_BLNK => BLNK,
        fetch_attribute_F_AT => F_AT,
        data_to_address_DB_PAR => DB_PAR,
        attribute_address_AT_ADR => AT_ADR,
        name_table_address_NT_ADR => NT_ADR,
        pattern_address_PAT_ADR => PAT_ADR,
        bus_DB_in => bus_DB,
        address_PA => PA,
        metaclock => metaclock
    );

    background: background_color port map(
        pclk => pclk,
        n_pclk => n_pclk,
        h0_delayed_H0_DD => H_DD(0),
        fetch_tile_a_F_TA => F_TA,
        fetch_tile_b_F_TB => F_TB,
        fetch_region_FO => FO,
        fetch_attribute_F_AT => F_AT,
        tile_h_THO => THO,
        tile_v_TVO => TVO,
        fine_h_FH => FH,
        bus_PD_in => PD,
        clip_background_CLPB => CLPB,
        background_color_BGC => BGC,
        metaclock => metaclock
    );
    -- #endregion

    -- #region VRAM
    vram: vram_controller port map(
        pclk => pclk,
        n_pclk => n_pclk,
        read_R7 => R7,
        write_W7 => W7,
        h0_delayed_H0_D => H0_D,
        blank_BLNK => BLNK,
        address_high_PA => PA(13 downto 8),
        address_latch_ALE => ALE,
        read_RD => RD,
        write_WR => WR,
        data_to_address_DB_PAR => DB_PAR,
        data_to_read_buffer_PD_RB => PD_RB,
        tile_step_TSTEP => TSTEP,
        palette_access_TH_MUX => TH_MUX,
        disconnect_read_buffer_XRB => XRB,
        metaclock => metaclock
    );

    data_buffer: read_buffer port map(
        register_clear_RC => RC,
        data_to_read_buffer_PD_RB => PD_RB,
        disconnect_read_buffer_XRB => XRB,
        bus_PD_in => PD,
        bus_DB_out => buffer_DB,
        metaclock => metaclock
    );
    -- #endregion

    -- #region Video
    multiplexer: picture_multiplexer port map(
        pclk => pclk,
        n_pclk => n_pclk,
        background_color_BGC => BGC,
        sprite_color_ZCOL => ZCOL,
        sprite_priority_ZPRIO => ZPRIO,
        ext_in_EXT_IN => ext_backdrop,
        tile_h_THO => THO,
        direct_color_TH_MUX => TH_MUX,
        palette_address_PAL => PAL,
        ext_out_EXT_OUT => ext_color,
        metaclock => metaclock
    );

    hit: sprite_zero_hit port map(
        pclk => pclk,
        background_color_BGC => BGC(1 downto 0),
        sprite_zero_opaque_SPR0HIT => SPR0HIT,
        sprite_zero_on_line_SPR0_EV => SPR0_EV,
        visible_VIS => VIS,
        vblank_clear_RESCL => RESCL,
        read_R2 => R2,
        bus_DB_out => hit_DB,
        metaclock => metaclock
    );

    palette: color_ram port map(
        pclk => pclk,
        n_pclk => n_pclk,
        palette_address_PAL => PAL,
        read_R7 => R7,
        direct_color_TH_MUX => TH_MUX,
        data_out_DB_PAR => DB_PAR,
        picture_PICTURE => PICTURE,
        greyscale_BnW => BnW,
        bus_DB_in => bus_DB,
        bus_DB_out => palette_DB,
        chroma_CC => CC,
        luma_LL => LL,
        metaclock => metaclock
    );

    video: video_generator port map(
        clock_CLK => clock_CLK,
        pclk => pclk,
        n_pclk => n_pclk,
        reset_RES => RES,
        chroma_CC => CC,
        luma_LL => LL,
        picture_PICTURE => PICTURE,
        sync_SYNC => SYNC,
        burst_BURST => BURST,
        emphasis_red_TR => TR,
        emphasis_green_TG => TG,
        emphasis_blue_TB => TB,
        dac_level_L => dac_level_L,
        tint_TINT => tint_TINT,
        pixel_color => pixel_color,
        pixel_POUT => pixel_POUT,
        metaclock => metaclock
    );
    -- #endregion

    -- #region Data bus
    pins_DB <= data_in when cpu_WR = '1' else (others => '1');
    drivers_DB <= pins_DB and vblank_DB and sprite_DB and hit_DB and buffer_DB and palette_DB;
    --! A CPU write drives every bit, and so do `$OAMDATA` reads and `$PPUDATA`
    --! reads from the read buffer. A `$PPUSTATUS` read drives bits 5-7, and a
    --! palette read bits 0-5. Reads of the write-only registers drive nothing.
    driven_DB <= (others => '1') when cpu_WR = '1' or R4 = '1' or (R7 = '1' and TH_MUX = '0')
        else "11100000" when R2 = '1'
        else "00111111" when R7 = '1'
        else (others => '0');
    bus_DB <= drivers_DB and (keeper_DB or driven_DB);

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            keeper_DB <= bus_DB;
        end if;
    end process;
    -- #endregion

    -- #region Pins
    data_out <= bus_DB when cpu_RD = '1' else (others => '1');
    interrupt_pin_n_INT <= not INT;

    address_data_out <= PA(7 downto 0) when RD = '0' else (others => '1');
    PD <= address_data_in;
    address_high <= PA(13 downto 8);
    address_latch_enable_ALE <= ALE;
    read_pin_n_RD <= not RD;
    write_pin_n_WR <= not WR;

    --! The EXT pins: in slave mode they're read, masked off in master mode;
    --! in master mode the multiplexer's colour is latched during `/PCLK` and
    --! driven out
    ext_backdrop <= ext_in and (3 downto 0 => EXT_SELECT);
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if n_pclk = '1' then
                ext_latch <= ext_color;
            end if;
        end if;
    end process;
    ext_out <= ext_latch when EXT_SELECT = '0' else (others => '1');
    -- #endregion
end architecture rtl;
