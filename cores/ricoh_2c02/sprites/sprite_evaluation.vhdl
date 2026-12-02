library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief Sprite evaluation: picks the next line's sprites, and addresses the
--! @ref oam
--! @details On each visible line, sprite evaluation searches the 64 sprites
--! in OAM for those on the next line, and copies the first 8 it finds into
--! the temp OAM. Then, during the sprite fetches, it reads the temp OAM out
--! to the @ref object_fifo and the pattern address register. It's made of:
--!
--! - **The main OAM counter**, the OAM address (`OAMADDR`). `$OAMADDR` writes
--!   load it from the data bus (@ref Ricoh_2C02_Signal_W3), and it steps
--!   after each `$OAMDATA` write (@ref Ricoh_2C02_Signal_OFETCH) and on every
--!   other dot of evaluation (@ref Ricoh_2C02_Signal_OMSTEP). While it
--!   searches for the next sprite, it counts in fours (@ref Ricoh_2C02_Signal_OMFG):
--!   bits 0 and 1 are cleared instead of counted, and the carry into bit 2
--!   is forced. During the sprite fetches (@ref Ricoh_2C02_Signal_OBJ_READ)
--!   it's held at 0.
--! - **The temp OAM counter**, a 5-bit counter of the temp OAM's bytes. It's
--!   cleared at the starts of evaluation and of the sprite fetches, and at
--!   the end of the line (@ref Ricoh_2C02_Signal_EVAL). It steps on every
--!   other dot while the temp OAM is being cleared or a sprite copied, and
--!   on the first four dots of each sprite's fetch.
--! - **The counter control**, which steps the counters and keeps three
--!   flip-flops: the temp OAM is full (@ref Ricoh_2C02_Signal_OAMCTR2),
--!   evaluation has stopped (@ref Ricoh_2C02_Signal_SPR_OV, after the 64th
--!   sprite or a ninth sprite on the line), and the sprite overflow flag,
--!   `$PPUSTATUS` bit 5, which only the end of vertical blank clears
--!   (@ref Ricoh_2C02_Signal_RESCL).
--! - **The @ref sprite_comparator**, which checks each byte read for a Y
--!   position on the line.
--! - **The comparison control**, which starts copying a sprite when the
--!   comparator finds it in range: a shift register, one stage per two dots,
--!   keeps the main counter counting in ones for the sprite's other three
--!   bytes (@ref Ricoh_2C02_Signal_COPY_OVF). It also keeps the sprite 0 flags
--!   (@ref Ricoh_2C02_Signal_SPR0_EV) and @ref Ricoh_2C02_Signal_PD_FIFO.
--! - **The OAM address multiplexer**: the temp OAM is addressed on every
--!   other dot of a visible line (H0'' high), and for the rest of the line
--!   while rendering is on (@ref Ricoh_2C02_Signal_OAM8).
--!
--! On a dot with H0'' low, the main OAM byte at the counter is read into the
--! OAM buffer, and on the next dot it's written to the temp OAM at the temp
--! counter, unless the temp OAM is full. Then the temp OAM byte is read
--! instead, which on a full temp OAM is the first sprite's Y position. That
--! comparison is what causes the sprite overflow bug: it's always in range,
--! so it makes the main counter count in ones rather than fours, and the
--! search goes on through the sprites' other bytes.
--!
--! The die clocks a few of the comparison control's latches on a `/PCLK` it
--! inverts locally, a little later than everyone else's, and delays
--! `DO_COPY` with a large capacitor, so that those latches see the values
--! from before PCLK rose. Here every latch closes at once, on the
--! @ref metaclock edge where its enable drops, which has the same effect.
--! Like the die's, the "positive edge" flip-flops in the comparison control
--! are latches open while their clock is low and their enable high.
--!
--! Each counter bit is a dynamic node, refreshed while its counter isn't
--! stepping or loading, plus a latch, open while it's refreshing, which
--! works out the bit's next value. A `$OAMADDR` write that lands on an
--! evaluation step loads the counter rather than stepping it (on the die
--! they fight).
--!
--! Every latch is sampled on the @ref metaclock while its enable is high.
entity sprite_evaluation is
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
        --! @ref Ricoh_2C02_Signal_RESCL
        clear_flags_RESCL: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_D "H0'"
        h0_delayed_H0_D: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_DD "H0''"
        h0_delayed_H0_DD: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_D "H2'" (the die distributes it inverted)
        h2_delayed_H2_D: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OFETCH, from the @ref oam
        oam_fetch_OFETCH: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_W3 "W3": the CPU is writing `$OAMADDR`
        write_W3: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_R2 "R2": the CPU is reading `$PPUSTATUS`
        read_R2: in std_ulogic;
        --! @ref Ricoh_2C02_DB
        bus_DB_in: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_DB: the sprite overflow flag on bit 5 during a
        --! `$PPUSTATUS` read, otherwise all ones
        bus_DB_out: out std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_OB, from the @ref oam
        object_bus_OB: in std_ulogic_vector(7 downto 0);
        --! The V counter's low 8 bits
        v_in: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_O_8_16 (`$PPUCTRL` bit 5)
        tall_sprites_O8_16: in std_ulogic;
        --! The OAM address, to the @ref oam (the die's `/OAM0`-`/OAM7`,
        --! inverted)
        oam_address_OAM: out std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_OAM8
        temp_oam_OAM8: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_OAMCTR2
        temp_full_OAMCTR2: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_SPR_OV
        sprite_overflow_SPR_OV: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_OV: the sprite's row on the line
        row_OV: out std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_PD_FIFO
        pattern_enable_PD_FIFO: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_SPR0_EV
        sprite_zero_SPR0_EV: out std_ulogic;
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity sprite_evaluation;

architecture rtl of sprite_evaluation is
    component sprite_comparator is
        port(
            pclk: in std_ulogic;
            object_bus_OB: in std_ulogic_vector(7 downto 0);
            v_in: in std_ulogic_vector(7 downto 0);
            tall_sprites_O8_16: in std_ulogic;
            copying_COPY_OVF: in std_ulogic;
            row_OV: out std_ulogic_vector(7 downto 0);
            in_range_OVZ: out std_ulogic;
            metaclock: in std_ulogic
        );
    end component;

    -- #region The main OAM counter
    --! The counter's dynamic nodes: the OAM address
    signal main_count: std_ulogic_vector(7 downto 0) := (others => '0');
    --! Each bit's value after a step, latched while the counter refreshes:
    --! the bit, or its complement if the carry into it is set
    signal main_next: std_ulogic_vector(7 downto 0) := (others => '0');
    --! The carry into each bit
    signal main_carries: std_ulogic_vector(7 downto 0);
    --! The carry out of bit 7 (`OMV`): the next step wraps
    signal OMV: std_ulogic;
    --! Count in fours (`Mode4`)
    signal mode4: std_ulogic;
    -- #endregion

    -- #region The temp OAM counter
    signal temp_count: std_ulogic_vector(4 downto 0) := (others => '0');
    signal temp_next: std_ulogic_vector(4 downto 0) := (others => '0');
    signal temp_carries: std_ulogic_vector(4 downto 0);
    --! The carry out of bit 4 (`TMV`): the temp OAM is on its last byte
    signal TMV: std_ulogic;
    -- #endregion

    -- #region Counter control
    --! Step the main counter
    signal OMSTEP: std_ulogic;
    --! Refresh the main counter: it isn't stepping or loading
    signal OMOUT: std_ulogic;
    --! Step the temp counter
    signal OSTEP: std_ulogic;
    --! Clear the temp counter
    signal ORES: std_ulogic;
    --! The latches the counter control reads, all open during /PCLK
    signal ofetch_latch: std_ulogic := '0';
    signal eval_latch: std_ulogic := '0';
    signal tmv_latch: std_ulogic := '0';
    signal omfg_latch: std_ulogic := '0';
    signal init_temp_latch: std_ulogic := '0';
    signal not_full_latch: std_ulogic := '1';
    --! `n3`, latched: high unless this is a copying dot of a visible part
    --! of a line
    signal no_step_latch: std_ulogic := '1';
    signal omv_latch: std_ulogic := '0';
    --! `n23`, latched: the temp OAM is full, or a counter boundary
    signal no_temp_step_latch: std_ulogic := '1';
    signal n3: std_ulogic;
    signal n13: std_ulogic;
    signal n16: std_ulogic;
    signal n20: std_ulogic;
    signal n22: std_ulogic;
    signal n25: std_ulogic;
    --! The three flip-flops
    signal temp_full: std_ulogic := '0';
    signal overflow_flag: std_ulogic := '0';
    signal stopped: std_ulogic := '0';
    -- #endregion

    -- #region Comparison control
    --! `DO_COPY`: the byte read is a Y position on the line, so copy the
    --! sprite
    signal do_copy: std_ulogic;
    --! `OMFG`: count the main counter in fours, to the next sprite
    signal OMFG: std_ulogic;
    --! `COPY_OVF`: the sprite's other three bytes are being copied
    signal COPY_OVF: std_ulogic;
    --! The copy shift register: latches open during `/PCLK` of a dot with
    --! H0'' high (`copy_in`), then PCLK (`copy_out`)
    signal copy_in: std_ulogic_vector(1 to 3) := (others => '0');
    signal copy_out: std_ulogic_vector(1 to 3) := (others => '0');
    --! Sprite 0 is on the next line (FF2), and on this one (FF1, inverted)
    signal sprite_zero_found: std_ulogic := '0';
    signal n_sprite_zero: std_ulogic := '1';
    signal not_in_range_latch: std_ulogic := '1';
    signal not_fetch_latch: std_ulogic := '1';
    signal pattern_enable: std_ulogic := '0';
    signal fetch_y: std_ulogic;
    -- #endregion

    signal OVZ: std_ulogic;
    signal temp_oam: std_ulogic;
begin
    comparator: sprite_comparator port map(
        pclk => pclk,
        object_bus_OB => object_bus_OB,
        v_in => v_in,
        tall_sprites_O8_16 => tall_sprites_O8_16,
        copying_COPY_OVF => COPY_OVF,
        row_OV => row_OV,
        in_range_OVZ => OVZ,
        metaclock => metaclock
    );

    -- #region The main OAM counter
    mode4 <= not blank_BLNK and OMFG;

    main_carry_chain: process(main_count, mode4)
        variable carry: std_ulogic;
    begin
        main_carries(0) <= '1';
        main_carries(1) <= main_count(0);
        -- Bits 0 and 1 are left out of the chain in Mode4
        carry := mode4 or (main_count(0) and main_count(1));
        for i in 2 to 7 loop
            main_carries(i) <= carry;
            carry := carry and main_count(i);
        end loop;
        OMV <= carry;
    end process;
    -- #endregion

    -- #region The temp OAM counter
    temp_carry_chain: process(temp_count)
        variable carry: std_ulogic;
    begin
        carry := '1';
        for i in 0 to 4 loop
            temp_carries(i) <= carry;
            carry := carry and temp_count(i);
        end loop;
        TMV <= carry;
    end process;
    -- #endregion

    -- #region Counter control
    n3 <= not ((not init_temp_I_OAM2 and visible_VIS) and h0_delayed_H0_DD);
    OMSTEP <= not ((no_step_latch or n_pclk) and not (ofetch_latch and not n_pclk));
    OMOUT <= OMSTEP nor write_W3;
    ORES <= not n_pclk and eval_latch;
    n13 <= temp_full nor (tmv_latch and OSTEP);
    n22 <= (omfg_latch and not init_temp_latch) nor h0_delayed_H0_D;
    n25 <= n22 nor (not h2_delayed_H2_D and object_read_OBJ_READ);
    OSTEP <= not no_temp_step_latch and not n_pclk and not n25;
    n16 <= not omfg_latch and not not_full_latch and not h0_delayed_H0_D and not n_pclk;
    n20 <= OMSTEP and omv_latch;
    -- #endregion

    -- #region Comparison control
    do_copy <= not init_temp_I_OAM2 and visible_VIS and not stopped and OVZ;
    COPY_OVF <= copy_out(1) or copy_out(2) or copy_out(3);
    OMFG <= COPY_OVF nor do_copy;
    fetch_y <= fetch_name_table_F_NT and h0_delayed_H0_DD;
    -- #endregion

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            -- The main counter
            if OMOUT = '1' then
                -- The latch takes the refreshed bit (cleared by the reset
                -- input, OBJ_READ) or the complement, and a step inverts it
                for i in 0 to 7 loop
                    if main_carries(i) = '1' then
                        main_next(i) <= not (main_count(i) and not object_read_OBJ_READ);
                    else
                        main_next(i) <= main_count(i);
                    end if;
                end loop;
            end if;
            if write_W3 = '1' then
                main_count <= bus_DB_in;
            elsif OMSTEP = '1' then
                main_count <= main_next;
                -- Blocked bits are cleared
                if mode4 = '1' then
                    main_count(1 downto 0) <= "00";
                end if;
            elsif OMOUT = '1' then
                -- Refresh, and hold at 0 during the sprite fetches
                if object_read_OBJ_READ = '1' then
                    main_count <= (others => '0');
                end if;
            end if;

            -- The temp counter: refreshed during /PCLK
            if n_pclk = '1' then
                temp_next <= temp_count xor temp_carries;
            end if;
            if ORES = '1' then
                temp_count <= (others => '0');
            elsif OSTEP = '1' then
                temp_count <= temp_next;
            end if;

            -- Counter control
            if n_pclk = '1' then
                ofetch_latch <= oam_fetch_OFETCH;
                eval_latch <= eval_boundary_EVAL;
                tmv_latch <= TMV;
                omfg_latch <= OMFG;
                init_temp_latch <= init_temp_I_OAM2;
                not_full_latch <= n13;
                no_step_latch <= n3;
                omv_latch <= OMV;
                no_temp_step_latch <= not n13 or eval_boundary_EVAL;
            end if;
            temp_full <= ORES nor n13;
            overflow_flag <= (n16 or overflow_flag) and not clear_flags_RESCL;
            stopped <= (n20 or n16 or stopped) and not init_temp_I_OAM2;

            -- Comparison control
            if (pclk nor not h0_delayed_H0_DD) = '1' then
                copy_in(1) <= do_copy;
                copy_in(2) <= copy_out(1);
                copy_in(3) <= copy_out(2);
            end if;
            if pclk = '1' then
                copy_out <= copy_in;
            end if;
            if pclk = '0' and start_eval_S_EV = '1' then
                sprite_zero_found <= do_copy;
            end if;
            if pclk = '0' and object_read_OBJ_READ = '1' then
                n_sprite_zero <= not sprite_zero_found;
            end if;
            if pclk = '0' then
                not_in_range_latch <= not OVZ;
                not_fetch_latch <= not fetch_y;
            end if;
            if pclk = '1' and not_fetch_latch = '0' then
                pattern_enable <= not not_in_range_latch;
            end if;
        end if;
    end process;

    temp_oam <= (not visible_VIS or h0_delayed_H0_DD) and not blank_BLNK;
    oam_address_OAM <= temp_count & main_count(2 downto 0) when temp_oam = '1'
        else main_count;
    temp_oam_OAM8 <= temp_oam;
    temp_full_OAMCTR2 <= temp_full;
    sprite_overflow_SPR_OV <= stopped;
    pattern_enable_PD_FIFO <= pattern_enable;
    sprite_zero_SPR0_EV <= not n_sprite_zero;

    bus_DB_out <= (5 => overflow_flag, others => '1') when read_R2 = '1'
        else (others => '1');
end architecture rtl;
