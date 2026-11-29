library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The tile counters: `v`, the VRAM address the PPU renders from and
--! the CPU accesses through `$PPUDATA`
--! @details NESdev calls these counters `v`. The die builds them as five
--! counters, each loaded from its group of the @ref scroll_registers:
--!
--! | Counter | Bits | `v` bits | Loaded with | Stepped with |
--! |---|---|---|---|---|
--! | TH, coarse X | 5 | 0-4 | THLOAD | THSTEP |
--! | TV, coarse Y | 5 | 5-9 | TVLOAD | TVSTEP |
--! | NTH | 1 | 10 | THLOAD | THSTEP |
--! | NTV | 1 | 11 | TVLOAD | TVSTEP |
--! | FV, fine Y | 3 | 12-14 | TVLOAD | TVSTEP |
--!
--! **Control.** Each counter loads or steps during `/PCLK`:
--!
--! - THSTEP steps the horizontal counters at the end of each background tile
--!   fetch (@ref Ricoh_2C02_Signal_F_TB with @ref Ricoh_2C02_Signal_H_DD
--!   "H0''": dots 8, 16, ... 256, 328 and 336).
--! - TVSTEP steps the vertical counters at @ref Ricoh_2C02_Signal_E_EV
--!   (dot 256).
--! - @ref Ricoh_2C02_Signal_TSTEP, after a `$PPUDATA` access, drives both.
--! - THLOAD copies the horizontal bits of `t` a dot after E_EV (dot 257).
--! - TVLOAD copies the vertical bits of `t` during
--!   @ref Ricoh_2C02_Signal_SC_CNT on the pre-render line
--!   (@ref Ricoh_2C02_Signal_RESCL): dots 280-304.
--! - The second `$PPUADDR` write sets a flip-flop. When the write ends, it
--!   travels through a latch in each phase, and then drives both loads,
--!   copying all of `t`. That's a dot or a dot and a half after the write,
--!   and the flip-flop clears itself as it does so.
--!
--! **Carries.** How the counters chain depends on
--! @ref Ricoh_2C02_Signal_BLNK:
--!
--! - While rendering, the horizontal and vertical counters are separate.
--!   Coarse X carries into NTH. Fine Y carries into coarse Y, which wraps
--!   from 29 to 0 carrying into NTV, or from 31 to 0 without a carry (its top
--!   carry isn't connected).
--! - While blanking, they're one 15-bit counter in `v` order, TH, TV, NTH,
--!   NTV, FV, for the CPU's `$PPUDATA` accesses. With
--!   @ref Ricoh_2C02_Signal_I_1_32 set, TH's carry in is cut and TV's is
--!   forced, so the counter steps by 32.
--!
--! The wrap at 29 works by a reset: the carry logic spots coarse Y at 29
--! with a carry in while the counters step (`TVZ`), and two latches later
--! drive `0/TV`, which pulls TV's outputs low and so clears the counter when
--! it refreshes in the next PCLK. TV's own carry logic reads the
--! complementary outputs, which `0/TV` doesn't touch.
--!
--! **Counter bits.** Each bit is a dynamic node, refreshed from itself during
--! PCLK. A step latch, open during PCLK, works out the bit's next value: the
--! bit toggled if the carry into it is set. A step during `/PCLK` moves the
--! node to it, and a load to the scroll register's bit.
--!
--! **Addresses.** The counters make two addresses for the
--! @ref ppu_address_multiplexer:
--!
--! - NT_ADR: `v` itself while blanking (bits 0-13, as the CPU's `$PPUDATA`
--!   address), or the name table byte `$PPUCTRL | (v & $0FFF)` while rendering.
--!   Bits 12 and 13 are gated with BLNK for that.
--! - AT_ADR: the attribute byte, `$23C0 | (v & $0C00) | ((v >> 4) & $38) |
--!   ((v >> 2) & $07)`. It's only used while rendering.
--!
--! Every latch is sampled on the @ref metaclock while its enable is high.
entity tile_counters is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! The second write to `$PPUADDR` (@ref Ricoh_2C02_Signal_W6_2)
        write_W6_2: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_SC_CNT
        scroll_counters_SC_CNT: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_RESCL
        vblank_clear_RESCL: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_E_EV
        end_evaluation_E_EV: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_TSTEP
        tile_step_TSTEP: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_F_TB
        fetch_tile_b_F_TB: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_DD "H0''"
        h0_delayed_H0_DD: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BLNK
        blank_BLNK: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_I_1_32
        increment_32_I_1_32: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_FV
        fine_v_FV: in std_ulogic_vector(2 downto 0);
        --! @ref Ricoh_2C02_Signal_NTH
        name_table_h_NTH: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_NTV
        name_table_v_NTV: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_TV
        tile_v_TV: in std_ulogic_vector(4 downto 0);
        --! @ref Ricoh_2C02_Signal_TH
        tile_h_TH: in std_ulogic_vector(4 downto 0);
        --! @ref Ricoh_2C02_Signal_AT_ADR
        attribute_address_AT_ADR: out std_ulogic_vector(13 downto 0);
        --! @ref Ricoh_2C02_Signal_NT_ADR
        name_table_address_NT_ADR: out std_ulogic_vector(13 downto 0);
        --! Coarse X, `v` bits 0-4 (@ref Ricoh_2C02_Signal_THO)
        tile_h_THO: out std_ulogic_vector(4 downto 0);
        --! Coarse Y, `v` bits 5-9 (@ref Ricoh_2C02_Signal_TVO)
        tile_v_TVO: out std_ulogic_vector(4 downto 0);
        --! Fine Y, `v` bits 12-14 (@ref Ricoh_2C02_Signal_FVO). The die
        --! sends it out inverted, as `/FVO`.
        fine_v_FVO: out std_ulogic_vector(2 downto 0);
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity tile_counters;

architecture rtl of tile_counters is
    -- #region Control
    --! SC_CNT, latched during PCLK
    signal scroll_counters: std_ulogic := '0';
    --! E_EV, latched during `/PCLK`, then during PCLK: a dot later
    signal end_evaluation_1: std_ulogic := '0';
    signal end_evaluation_2: std_ulogic := '0';
    --! The `$PPUADDR` flip-flop: set by the second write, cleared by the load
    signal copy_pending: std_ulogic := '0';
    --! The flip-flop once the write has ended, latched during `/PCLK`, then
    --! during PCLK
    signal copy_1: std_ulogic := '0';
    signal copy_2: std_ulogic := '0';
    signal copy_request: std_ulogic;

    signal step_h: std_ulogic;
    signal step_v: std_ulogic;
    signal load_h: std_ulogic;
    signal load_v: std_ulogic;
    -- #endregion

    -- #region Carries
    signal carry_in_th: std_ulogic;
    signal carry_in_tv: std_ulogic;
    signal carry_in_nth: std_ulogic;
    signal carry_in_ntv: std_ulogic;
    signal carry_in_fv: std_ulogic;
    --! The carry out of NTH and of NTV
    signal carry_out_nth: std_ulogic;
    signal carry_out_ntv: std_ulogic;
    --! Coarse Y is at 29 with a carry in, while rendering
    signal tv_wraps_TVZ: std_ulogic;
    --! TVZ, latched during PCLK, then `/PCLK`
    signal tv_wraps_1: std_ulogic := '0';
    signal tv_wraps_2: std_ulogic := '0';
    --! TVSTEP, latched during `/PCLK`
    signal tv_stepped: std_ulogic := '0';
    --! `0/TV`: pulls coarse Y's outputs low
    signal clear_tv_Z_TV: std_ulogic;
    -- #endregion

    -- #region Counters
    --! Each counter bit's node
    signal th: std_ulogic_vector(4 downto 0) := (others => '0');
    signal tv: std_ulogic_vector(4 downto 0) := (others => '0');
    signal nth: std_ulogic := '0';
    signal ntv: std_ulogic := '0';
    signal fv: std_ulogic_vector(2 downto 0) := (others => '0');
    --! Each bit's step latch: its next value
    signal th_next: std_ulogic_vector(4 downto 0) := (others => '0');
    signal tv_next: std_ulogic_vector(4 downto 0) := (others => '0');
    signal nth_next: std_ulogic := '0';
    signal ntv_next: std_ulogic := '0';
    signal fv_next: std_ulogic_vector(2 downto 0) := (others => '0');
    --! The carry into each bit of TH, TV and FV
    signal th_carries: std_ulogic_vector(4 downto 0);
    signal tv_carries: std_ulogic_vector(4 downto 0);
    signal fv_carries: std_ulogic_vector(2 downto 0);
    --! TV's outputs, low during `0/TV`
    signal tv_out: std_ulogic_vector(4 downto 0);
    -- #endregion
begin
    -- #region Control
    copy_request <= copy_pending and not write_W6_2;

    step_h <= n_pclk and (tile_step_TSTEP or (fetch_tile_b_F_TB and h0_delayed_H0_DD));
    step_v <= n_pclk and (tile_step_TSTEP or end_evaluation_E_EV);
    load_h <= n_pclk and (copy_2 or end_evaluation_2);
    load_v <= n_pclk and (copy_2 or (scroll_counters and vblank_clear_RESCL));

    control: process(metaclock)
    begin
        if rising_edge(metaclock) then
            if pclk = '1' then
                scroll_counters <= scroll_counters_SC_CNT;
                end_evaluation_2 <= end_evaluation_1;
                copy_2 <= copy_1;
            end if;
            if n_pclk = '1' then
                end_evaluation_1 <= end_evaluation_E_EV;
                copy_1 <= copy_request;
            end if;

            if write_W6_2 = '1' then
                copy_pending <= '1';
            elsif n_pclk = '1' and copy_2 = '1' then
                copy_pending <= '0';
            end if;
        end if;
    end process;
    -- #endregion

    -- #region Carries
    carry_in_th <= not (blank_BLNK and increment_32_I_1_32);
    carry_in_tv <= ((not blank_BLNK) and fv(0) and fv(1) and fv(2))
        or (blank_BLNK and th(0) and th(1) and th(2) and th(3) and th(4))
        or (blank_BLNK and increment_32_I_1_32);
    tv_wraps_TVZ <= (not blank_BLNK) and carry_in_tv
        and tv(0) and not tv(1) and tv(2) and tv(3) and tv(4);
    carry_in_nth <= (blank_BLNK and carry_in_tv
            and tv(0) and tv(1) and tv(2) and tv(3) and tv(4))
        or ((not blank_BLNK) and th(0) and th(1) and th(2) and th(3) and th(4));
    carry_out_nth <= nth and carry_in_nth;
    carry_in_ntv <= (blank_BLNK and carry_out_nth) or tv_wraps_TVZ;
    carry_out_ntv <= ntv and carry_in_ntv;
    carry_in_fv <= (not blank_BLNK) or carry_out_ntv;

    clear_tv_Z_TV <= tv_wraps_2 and tv_stepped;

    wrap_latches: process(metaclock)
    begin
        if rising_edge(metaclock) then
            if pclk = '1' then
                tv_wraps_1 <= tv_wraps_TVZ;
            end if;
            if n_pclk = '1' then
                tv_wraps_2 <= tv_wraps_1;
                tv_stepped <= step_v;
            end if;
        end if;
    end process;

    carry_chains: process(th, tv, fv, carry_in_th, carry_in_tv, carry_in_fv)
        variable carry: std_ulogic;
    begin
        carry := carry_in_th;
        for i in 0 to 4 loop
            th_carries(i) <= carry;
            carry := carry and th(i);
        end loop;
        carry := carry_in_tv;
        for i in 0 to 4 loop
            tv_carries(i) <= carry;
            carry := carry and tv(i);
        end loop;
        carry := carry_in_fv;
        for i in 0 to 2 loop
            fv_carries(i) <= carry;
            carry := carry and fv(i);
        end loop;
    end process;
    -- #endregion

    -- #region Counters
    counters: process(metaclock)
    begin
        if rising_edge(metaclock) then
            if pclk = '1' then
                th_next <= th xor th_carries;
                tv_next <= tv xor tv_carries;
                nth_next <= nth xor carry_in_nth;
                ntv_next <= ntv xor carry_in_ntv;
                fv_next <= fv xor fv_carries;
                -- The refresh: only TV's outputs can differ from its nodes
                tv <= tv_out;
            end if;

            if load_h = '1' then
                th <= tile_h_TH;
                nth <= name_table_h_NTH;
            elsif step_h = '1' then
                th <= th_next;
                nth <= nth_next;
            end if;

            if load_v = '1' then
                tv <= tile_v_TV;
                ntv <= name_table_v_NTV;
                fv <= fine_v_FV;
            elsif step_v = '1' then
                tv <= tv_next;
                ntv <= ntv_next;
                fv <= fv_next;
            end if;
        end if;
    end process;

    tv_out <= tv when clear_tv_Z_TV = '0' else (others => '0');
    -- #endregion

    -- #region Addresses
    name_table_address_NT_ADR <= (fv(1) or not blank_BLNK) & (fv(0) and blank_BLNK)
        & ntv & nth & tv_out & th;
    attribute_address_AT_ADR <= (fv(1) or not blank_BLNK) & (fv(0) and blank_BLNK)
        & ntv & nth & "1111" & tv_out(4 downto 2) & th(4 downto 2);
    -- #endregion

    tile_h_THO <= th;
    tile_v_TVO <= tv_out;
    fine_v_FVO <= fv;
end architecture rtl;
