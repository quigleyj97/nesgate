library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The VBlank flag, which `$PPUSTATUS` bit 7 reads and which drives the
--! `/INT` pin
--! @details Three parts:
--!
--! - **Edge detector.** @ref Ricoh_2C02_Signal_VSET (line 241) is latched
--!   during PCLK, then again during `/PCLK`. The flag is set during the
--!   first PCLK in which `VSET` is high and the second latch still holds the
--!   line before's: dot 1 of line 241.
--! - **The flag.** A set-reset flip-flop, cleared by
--!   @ref Ricoh_2C02_Signal_RESCL (dot 1 of the pre-render line) and by
--!   reading `$PPUSTATUS` (@ref Ricoh_2C02_Signal_R2). A read holds it clear for
--!   as long as it lasts, so a read that overlaps the set pulse means the
--!   flag never sets that frame.
--! - **The read latch.** Open while `$PPUSTATUS` isn't being read, so a read sees
--!   the flag as it was when the read began, and drives it onto
--!   @ref Ricoh_2C02_DB bit 7. A read that begins just before the flag is set
--!   reads 0 and suppresses the flag (and the interrupt) for the frame.
--!
--! @ref Ricoh_2C02_Signal_INT is the flag ANDed with the `$PPUCTRL` bit 7
--! enable (@ref Ricoh_2C02_Signal_VBL), so enabling it while the flag is
--! set raises the interrupt straight away.
--!
--! The latches and the flip-flop are sampled on the @ref metaclock.
entity vblank_interrupt is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_VSET
        vblank_set_VSET: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_RESCL
        vblank_clear_RESCL: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_VBL
        enable_nmi_VBL: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_R2
        read_R2: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_INT: high to pull the `/INT` pin low
        interrupt_INT: out std_ulogic;
        --! @ref Ricoh_2C02_DB "DB" driver: the flag on bit 7 while `$PPUSTATUS` is
        --! read, all ones otherwise
        bus_DB_out: out std_ulogic_vector(7 downto 0);
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity vblank_interrupt;

architecture rtl of vblank_interrupt is
    --! `vset_latch1`, open during PCLK
    signal vset_now: std_ulogic := '0';
    --! `vset_latch2`, open during `/PCLK`
    signal vset_before: std_ulogic := '0';
    signal set_flag: std_ulogic;
    --! The VBlank flag
    signal flag: std_ulogic := '0';
    --! `db_latch`: the flag, while `$PPUSTATUS` isn't being read
    signal read_value: std_ulogic := '0';
begin
    set_flag <= pclk and vblank_set_VSET and not vset_before;

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if pclk = '1' then
                vset_now <= vblank_set_VSET;
            end if;
            if n_pclk = '1' then
                vset_before <= vset_now;
            end if;

            if (vblank_clear_RESCL or read_R2) = '1' then
                flag <= '0';
            elsif set_flag = '1' then
                flag <= '1';
            end if;

            if read_R2 = '0' then
                read_value <= flag;
            end if;
        end if;
    end process;

    interrupt_INT <= flag and enable_nmi_VBL;
    bus_DB_out <= (read_value or not read_R2) & "1111111";
end architecture rtl;
