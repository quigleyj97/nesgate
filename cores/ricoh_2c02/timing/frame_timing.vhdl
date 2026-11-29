library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The H and V counters, their decoders and the timing generator,
--! wired together
--! @details This is the loop that times every frame: the H counter
--! (@ref hv_counter) counts the dots of a line and the V counter the lines
--! of a frame, the @ref hv_decoder picks out the dots and lines that matter,
--! and the @ref ppu_timing_generator latches them into control signals,
--! including the ones that clear the counters (@ref Ricoh_2C02_Signal_HC,
--! @ref Ricoh_2C02_Signal_VC) and step the V counter
--! (@ref Ricoh_2C02_Signal_V_IN). The decoder's `VB` and `BLNK` inputs come
--! back from the timing generator.
--!
--! The result is the NTSC frame: 341 dots a line, 262 lines a frame, the
--! picture on lines 0-239, VBlank from line 241, and the pre-render line 261.
--! While rendering (@ref Ricoh_2C02_Signal_BLACK low), every other frame is a
--! dot short: the pre-render line ends at dot 339.
--!
--! The ports are the timing generator's, plus the two counts. See
--! @ref ppu_timing_generator for each signal.
entity frame_timing is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_RES
        reset_RES: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBCLIP
        clip_objects_OBCLIP: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BGCLIP
        clip_background_BGCLIP: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BLACK
        black_BLACK: in std_ulogic;

        --! The H counter, H0-H8: the dot
        h_out: out std_ulogic_vector(8 downto 0);
        --! The V counter, V0-V8: the line
        v_out: out std_ulogic_vector(8 downto 0);

        --! @ref Ricoh_2C02_Signal_H_D "H0'"
        h0_delayed_H0_D: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_D "H1'"
        h1_delayed_H1_D: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_D "H2'"
        h2_delayed_H2_D: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_DD "H0''-H5''"
        h_delayed_H_DD: out std_ulogic_vector(5 downto 0);
        --! @ref Ricoh_2C02_Signal_S_EV
        start_evaluation_S_EV: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_CLIP_O
        clip_objects_CLIP_O: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_CLIP_B
        clip_background_CLIP_B: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_Z_HPOS
        clear_hpos_Z_HPOS: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_EVAL
        evaluation_EVAL: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_E_EV
        end_evaluation_E_EV: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_I_OAM2
        init_oam2_I_OAM2: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBJ_READ
        object_read_OBJ_READ: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_VIS
        visible_VIS: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_F_NT
        fetch_name_table_F_NT: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_F_TB
        fetch_tile_b_F_TB: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_F_TA
        fetch_tile_a_F_TA: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_FO
        fetch_region_FO: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_F_AT
        fetch_attribute_F_AT: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_SC_CNT
        scroll_copy_SC_CNT: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_BURST
        burst_BURST: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_SYNC
        sync_SYNC: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_PICTURE
        picture_PICTURE: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_RESCL
        vblank_clear_RESCL: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_VB
        vblank_VB: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_BLNK
        blank_BLNK: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_VSET
        vblank_set_VSET: out std_ulogic;

        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity frame_timing;

architecture rtl of frame_timing is
    component hv_counter is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            reset_RES: in std_ulogic;
            clear: in std_ulogic;
            carry_in: in std_ulogic;
            value_out: out std_ulogic_vector(8 downto 0);
            metaclock: in std_ulogic
        );
    end component;
    component hv_decoder is
        port(
            h_in: in std_ulogic_vector(8 downto 0);
            v_in: in std_ulogic_vector(8 downto 0);
            vblank_VB: in std_ulogic;
            blank_BLNK: in std_ulogic;
            h_rows_HPLA: out std_ulogic_vector(23 downto 0);
            v_rows_VPLA: out std_ulogic_vector(8 downto 0)
        );
    end component;
    component ppu_timing_generator is
        port(
            pclk: in std_ulogic;
            n_pclk: in std_ulogic;
            reset_RES: in std_ulogic;
            h_in: in std_ulogic_vector(8 downto 0);
            v_in: in std_ulogic_vector(8 downto 0);
            h_rows_HPLA: in std_ulogic_vector(23 downto 0);
            v_rows_VPLA: in std_ulogic_vector(8 downto 0);
            clip_objects_OBCLIP: in std_ulogic;
            clip_background_BGCLIP: in std_ulogic;
            black_BLACK: in std_ulogic;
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
            v_step_V_IN: out std_ulogic;
            h_clear_HC: out std_ulogic;
            v_clear_VC: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;

    for h_counter: hv_counter use entity work.hv_counter;
    for v_counter: hv_counter use entity work.hv_counter;
    for decoder: hv_decoder use entity work.hv_decoder;
    for generator: ppu_timing_generator use entity work.ppu_timing_generator;

    signal h: std_ulogic_vector(8 downto 0);
    signal v: std_ulogic_vector(8 downto 0);
    signal h_rows: std_ulogic_vector(23 downto 0);
    signal v_rows: std_ulogic_vector(8 downto 0);
    signal vblank: std_ulogic;
    signal blank: std_ulogic;
    signal v_step: std_ulogic;
    signal h_clear: std_ulogic;
    signal v_clear: std_ulogic;
begin
    h_counter: hv_counter port map(
        pclk => pclk,
        n_pclk => n_pclk,
        reset_RES => reset_RES,
        clear => h_clear,
        carry_in => '1',
        value_out => h,
        metaclock => metaclock
    );

    v_counter: hv_counter port map(
        pclk => pclk,
        n_pclk => n_pclk,
        reset_RES => reset_RES,
        clear => v_clear,
        carry_in => v_step,
        value_out => v,
        metaclock => metaclock
    );

    decoder: hv_decoder port map(
        h_in => h,
        v_in => v,
        vblank_VB => vblank,
        blank_BLNK => blank,
        h_rows_HPLA => h_rows,
        v_rows_VPLA => v_rows
    );

    generator: ppu_timing_generator port map(
        pclk => pclk,
        n_pclk => n_pclk,
        reset_RES => reset_RES,
        h_in => h,
        v_in => v,
        h_rows_HPLA => h_rows,
        v_rows_VPLA => v_rows,
        clip_objects_OBCLIP => clip_objects_OBCLIP,
        clip_background_BGCLIP => clip_background_BGCLIP,
        black_BLACK => black_BLACK,
        h0_delayed_H0_D => h0_delayed_H0_D,
        h1_delayed_H1_D => h1_delayed_H1_D,
        h2_delayed_H2_D => h2_delayed_H2_D,
        h_delayed_H_DD => h_delayed_H_DD,
        start_evaluation_S_EV => start_evaluation_S_EV,
        clip_objects_CLIP_O => clip_objects_CLIP_O,
        clip_background_CLIP_B => clip_background_CLIP_B,
        clear_hpos_Z_HPOS => clear_hpos_Z_HPOS,
        evaluation_EVAL => evaluation_EVAL,
        end_evaluation_E_EV => end_evaluation_E_EV,
        init_oam2_I_OAM2 => init_oam2_I_OAM2,
        object_read_OBJ_READ => object_read_OBJ_READ,
        visible_VIS => visible_VIS,
        fetch_name_table_F_NT => fetch_name_table_F_NT,
        fetch_tile_b_F_TB => fetch_tile_b_F_TB,
        fetch_tile_a_F_TA => fetch_tile_a_F_TA,
        fetch_region_FO => fetch_region_FO,
        fetch_attribute_F_AT => fetch_attribute_F_AT,
        scroll_copy_SC_CNT => scroll_copy_SC_CNT,
        burst_BURST => burst_BURST,
        sync_SYNC => sync_SYNC,
        picture_PICTURE => picture_PICTURE,
        vblank_clear_RESCL => vblank_clear_RESCL,
        vblank_VB => vblank,
        blank_BLNK => blank,
        vblank_set_VSET => vblank_set_VSET,
        v_step_V_IN => v_step,
        h_clear_HC => h_clear,
        v_clear_VC => v_clear,
        metaclock => metaclock
    );

    h_out <= h;
    v_out <= v;
    vblank_VB <= vblank;
    blank_BLNK <= blank;
end architecture rtl;
