library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The timing generator, which turns the H and V counts into the
--! control signals the rest of the PPU runs on
--! @details The datasheet calls this block "T.G.": a set of latches and
--! set-reset flip-flops behind the @ref hv_decoder, each of which is high
--! over some range of dots or lines. It has five parts:
--!
--! - **Delayed H.** H0-H5 latched during `/PCLK` (H0', H1', H2'), then again
--!   during the next PCLK (H0''-H5''). Logic that runs on PCLK can't read the
--!   counter directly, since it changes during PCLK, so it reads these: H''
--!   during a dot is the H of the dot before.
--! - **Horizontal logic.** Most H decoder rows are latched during `/PCLK` and
--!   again during the next PCLK, so each output is high over its row's dots
--!   delayed by one: @ref Ricoh_2C02_Signal_I_OAM2 is high during dots 1-64
--!   because row 8 matches 0-63. A few outputs are only latched once, and
--!   the rest come from flip-flops that rows set and reset: front porch,
--!   back porch, HBlank and color burst.
--! - **Vertical logic.** V decoder rows latched during `/PCLK`, and the
--!   VSync, picture, VBlank and BLNK flip-flops.
--! - **Even/odd.** A flip-flop that toggles every frame, when V8 rises. On
--!   every other frame, while rendering, it clears the H counter at dot 339
--!   of the pre-render line instead of 340, skipping a dot.
--! - **Counter control.** @ref Ricoh_2C02_Signal_HC at dot 340 (or 339),
--!   @ref Ricoh_2C02_Signal_VC at the same time on line 261, and
--!   @ref Ricoh_2C02_Signal_V_IN at dot 340.
--!
--! The real flip-flops are cross-coupled NOR gates, and the even/odd
--! flip-flop is two multiplexers in a loop. Each is modeled as a register
--! sampled on the @ref metaclock (reset wins when both inputs are high, like
--! the NOR pair), as are the latches, while their enable is high. So each
--! flip-flop adds a metaclock cycle to the path through it.
--!
--! Several outputs keep the die's level even though the die's name for them
--! has a slash: see @ref Ricoh_2C02_Signal_FO.
entity ppu_timing_generator is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_RES
        reset_RES: in std_ulogic;
        --! The H counter
        h_in: in std_ulogic_vector(8 downto 0);
        --! The V counter
        v_in: in std_ulogic_vector(8 downto 0);
        --! The @ref hv_decoder "H decoder's" rows
        h_rows_HPLA: in std_ulogic_vector(23 downto 0);
        --! The @ref hv_decoder "V decoder's" rows
        v_rows_VPLA: in std_ulogic_vector(8 downto 0);
        --! @ref Ricoh_2C02_Signal_OBCLIP
        clip_objects_OBCLIP: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BGCLIP
        clip_background_BGCLIP: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BLACK
        black_BLACK: in std_ulogic;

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

        --! @ref Ricoh_2C02_Signal_V_IN
        v_step_V_IN: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_HC
        h_clear_HC: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_VC
        v_clear_VC: out std_ulogic;

        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity ppu_timing_generator;

architecture rtl of ppu_timing_generator is
    -- #region Delayed H
    --! H0-H5, latched during `/PCLK`
    signal h_delayed: std_ulogic_vector(5 downto 0) := (others => '0');
    --! The same, latched again during PCLK
    signal h_delayed_twice: std_ulogic_vector(5 downto 0) := (others => '0');
    -- #endregion

    -- #region Horizontal logic
    --! The H decoder rows, latched during `/PCLK`. Every row has a latch,
    --! named after what it's for on the die (`fp_latch1` is row 0's).
    signal h_rows: std_ulogic_vector(23 downto 0) := (others => '0');
    -- The second latches, open during PCLK. The die stores most of them
    -- inverted and reads the inverted output, which comes to the same: each
    -- holds its row as it was latched during the last `/PCLK`.
    signal start_evaluation: std_ulogic := '0';
    signal not_clipped_o: std_ulogic := '0';
    signal not_clipped_b: std_ulogic := '0';
    signal clear_hpos: std_ulogic := '0';
    --! The die's `/EVAL`
    signal n_evaluation: std_ulogic := '1';
    signal end_evaluation: std_ulogic := '0';
    signal init_oam2: std_ulogic := '0';
    signal object_read: std_ulogic := '0';
    signal visible: std_ulogic := '0';
    signal fetch_name_table: std_ulogic := '0';
    signal tile_b: std_ulogic := '0';
    signal tile_a: std_ulogic := '0';
    --! `fo_latch3`: outside the fetch region, as of the last `/PCLK`
    signal outside_fetch_latched: std_ulogic := '1';
    --! `sync_latch1`: the color burst flip-flop's inverted output
    signal n_burst_latched: std_ulogic := '1';
    --! `sync_latch2`: the front porch flip-flop
    signal front_porch_latched: std_ulogic := '0';

    --! Front porch: set at dot 256, reset at 279
    signal front_porch: std_ulogic := '0';
    --! BPORCH: set at dot 270, reset at 328
    signal back_porch: std_ulogic := '0';
    --! The die's `/HB`, which is high during HBlank: set at dot 279, reset
    --! at 304
    signal hblank: std_ulogic := '0';
    --! Color burst: set at dot 308, reset at 323
    signal burst: std_ulogic := '0';

    --! Outside dots 0-255 and 320-335: the NOR of the fetch region rows
    signal outside_fetch: std_ulogic;
    --! Dots 8-255, outside VBlank: the NOR of the clip rows
    signal not_clip_area: std_ulogic;
    signal sync: std_ulogic;
    -- #endregion

    -- #region Vertical logic
    --! The V decoder rows, latched during `/PCLK` (rows 4-8; rows 0-3 feed
    --! the flip-flops directly)
    signal v_rows: std_ulogic_vector(8 downto 4) := (others => '0');
    --! The VSync flip-flop: set at line 244, reset at 247, both at the start
    --! of HBlank
    signal vsync_frame: std_ulogic := '0';
    --! The die's `VSYNC`, latched during PCLK: low during HBlank and over the
    --! VSync lines
    signal not_vsync: std_ulogic := '1';
    --! The picture flip-flop: high from line 241 to line 261, both from the
    --! start of the back porch
    signal outside_picture_lines: std_ulogic := '0';
    --! `pic_latch1` and `pic_latch2`, the two halves of `/PICTURE`
    signal outside_picture_latched: std_ulogic := '1';
    signal back_porch_latched: std_ulogic := '1';
    --! The VBlank flip-flop (VB): set at line 240, reset at line 0
    signal vblank: std_ulogic := '0';
    --! The BLNK flip-flop: set at line 240, reset at line 261
    signal blank_lines: std_ulogic := '0';
    signal vblank_clear: std_ulogic := '0';
    -- #endregion

    -- #region Even/odd
    --! The even/odd flip-flop's first latch, open while V8 is low
    signal odd_next: std_ulogic := '1';
    --! Its second latch, open while V8 is high: high on the frames that
    --! don't skip a dot
    signal odd_frame: std_ulogic := '0';
    --! The die's `EvenOddOut`: skip dot 340
    signal skip_dot: std_ulogic;
    -- #endregion

    -- #region Counter control
    --! `ctrl_latch1`: clear the H counter
    signal h_clear: std_ulogic := '0';
    --! `ctrl_latch2`: V row 2, line 261
    signal last_line: std_ulogic := '0';
    -- #endregion
begin
    outside_fetch <= not (h_rows(14) or h_rows(15));
    not_clip_area <= not h_rows(3) and h_rows(4);
    sync <= not (front_porch_latched or not_vsync);
    skip_dot <= not (odd_frame and not reset_RES) and h_rows_HPLA(5) and vblank_clear;

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            -- #region /PCLK latches
            if n_pclk = '1' then
                h_delayed <= h_in(5 downto 0);
                h_rows <= h_rows_HPLA;
                v_rows <= v_rows_VPLA(8 downto 4);
                h_clear <= h_rows_HPLA(23) or skip_dot;
                last_line <= v_rows_VPLA(2);
            end if;
            -- #endregion

            -- #region PCLK latches
            if pclk = '1' then
                h_delayed_twice <= h_delayed;
                start_evaluation <= h_rows(2);
                not_clipped_o <= not_clip_area;
                not_clipped_b <= not_clip_area;
                clear_hpos <= h_rows(5);
                n_evaluation <= not (h_rows(5) or h_rows(6) or h_rows(7));
                end_evaluation <= h_rows(7);
                init_oam2 <= h_rows(8);
                object_read <= h_rows(9);
                visible <= h_rows(10);
                fetch_name_table <= h_rows(11);
                tile_b <= h_rows(12);
                tile_a <= h_rows(13);
                outside_fetch_latched <= outside_fetch;
                n_burst_latched <= not burst;
                front_porch_latched <= front_porch;

                not_vsync <= not (hblank or vsync_frame);
                outside_picture_latched <= outside_picture_lines;
                back_porch_latched <= back_porch;
                vblank_clear <= v_rows(8);
            end if;
            -- #endregion

            -- #region Flip-flops
            if h_rows(0) = '1' then
                front_porch <= '0';
            elsif h_rows(1) = '1' then
                front_porch <= '1';
            end if;
            if h_rows(18) = '1' then
                back_porch <= '0';
            elsif h_rows(17) = '1' then
                back_porch <= '1';
            end if;
            if h_rows(20) = '1' then
                hblank <= '0';
            elsif h_rows(19) = '1' then
                hblank <= '1';
            end if;
            if h_rows(21) = '1' then
                burst <= '0';
            elsif h_rows(22) = '1' then
                burst <= '1';
            end if;

            if (hblank and v_rows_VPLA(0)) = '1' then
                vsync_frame <= '0';
            elsif (hblank and v_rows_VPLA(1)) = '1' then
                vsync_frame <= '1';
            end if;
            if (back_porch and v_rows_VPLA(2)) = '1' then
                outside_picture_lines <= '0';
            elsif (back_porch and v_rows_VPLA(3)) = '1' then
                outside_picture_lines <= '1';
            end if;
            if v_rows(5) = '1' then
                vblank <= '0';
            elsif v_rows(6) = '1' then
                vblank <= '1';
            end if;
            if v_rows(7) = '1' then
                blank_lines <= '0';
            elsif v_rows(6) = '1' then
                blank_lines <= '1';
            end if;

            -- The even/odd flip-flop toggles as V8 rises. While V8 is low,
            -- reset clears it, through the NOR that feeds the second
            -- latch back to itself.
            if v_in(8) = '0' then
                odd_next <= not odd_frame;
                odd_frame <= odd_frame and not reset_RES;
            else
                odd_frame <= odd_next;
            end if;
            -- #endregion
        end if;
    end process;

    h0_delayed_H0_D <= h_delayed(0);
    h1_delayed_H1_D <= h_delayed(1);
    h2_delayed_H2_D <= h_delayed(2);
    h_delayed_H_DD <= h_delayed_twice;

    start_evaluation_S_EV <= start_evaluation;
    clip_objects_CLIP_O <= clip_objects_OBCLIP and not not_clipped_o;
    clip_background_CLIP_B <= clip_background_BGCLIP and not not_clipped_b;
    clear_hpos_Z_HPOS <= clear_hpos;
    evaluation_EVAL <= not n_evaluation;
    end_evaluation_E_EV <= end_evaluation;
    init_oam2_I_OAM2 <= init_oam2;
    object_read_OBJ_READ <= object_read;
    visible_VIS <= visible;
    fetch_name_table_F_NT <= fetch_name_table;
    fetch_tile_b_F_TB <= tile_b and not outside_fetch_latched;
    fetch_tile_a_F_TA <= tile_a and not outside_fetch_latched;
    fetch_region_FO <= not outside_fetch_latched;
    fetch_attribute_F_AT <= h_rows(16) and not outside_fetch;
    scroll_copy_SC_CNT <= hblank and not black_BLACK;
    sync_SYNC <= sync;
    burst_BURST <= not (n_burst_latched or sync);

    picture_PICTURE <= not (outside_picture_latched or back_porch_latched);
    vblank_clear_RESCL <= vblank_clear;
    vblank_VB <= vblank;
    blank_BLNK <= blank_lines or black_BLACK;
    vblank_set_VSET <= v_rows(4);

    v_step_V_IN <= h_rows_HPLA(23);
    h_clear_HC <= h_clear;
    v_clear_VC <= h_clear and last_line;
end architecture rtl;
