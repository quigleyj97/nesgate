library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The VRAM controller: drives ALE, `/RD` and `/WR` for rendering
--! fetches and for the CPU's `$PPUDATA` accesses
--! @details The PPU's VRAM bus multiplexes the low address byte with the
--! data on AD0-AD7: the PPU puts the address out with ALE high, an external
--! latch holds it, and then the bus carries the data. Every access is two
--! dots, an ALE dot and a data dot.
--!
--! **Rendering.** While rendering (@ref Ricoh_2C02_Signal_BLNK low), the
--! controller runs one access every two dots from
--! @ref Ricoh_2C02_Signal_H_D "H0'": ALE during the PCLK half of the odd
--! dots, and RD through the even dots. The @ref ppu_address_multiplexer picks
--! what each access fetches.
--!
--! **`$PPUDATA`.** The CPU's accesses don't wait for the pixel clock. Each one
--! sets a flip-flop, one for writes and one for reads, which waits for the
--! CPU's strobe to end and then sends a pulse down a delay line of four
--! latches, alternating phases. The delay line makes, a dot apart:
--!
--! 1. ALE, putting `v` out as the address.
--! 2. For a write, DB/PAR: the @ref ppu_address_multiplexer puts the data
--!    bus out on AD0-AD7 instead of the address, and WR goes high, unless the
--!    address is in the palette. For a read, PD/RB: RD goes high, and the
--!    @ref read_buffer takes the byte VRAM puts on the bus.
--! 3. TSTEP, which steps `v` (see @ref tile_counters): for a write, the PCLK
--!    after DB/PAR, latched; for a read, PD/RB itself.
--!
--! The end of the delay line clears the flip-flop again. The CPU's data has
--! left the bus by the time DB/PAR puts it out, so the write relies on the
--! internal data bus keeping its last value.
--!
--! **Palette.** While blanking, an address of `$3F00` or above makes TH/MUX
--! high: the picture multiplexer then indexes the palette with the address,
--! a write goes to the palette instead of VRAM (WR stays low), and a read
--! takes the palette entry instead of the read buffer (XRB stays high). A
--! palette read still fills the read buffer, with whatever VRAM holds under
--! the palette.
--!
--! @ref Ricoh_2C02_Signal_XRB disconnects the read buffer from the data bus:
--! it's only low while the CPU reads `$PPUDATA` outside the palette, so the CPU
--! gets the buffer as it was before the read.
--!
--! Every latch and flip-flop is sampled on the @ref metaclock.
entity vram_controller is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! Reading `$PPUDATA` (@ref Ricoh_2C02_Signal_R7)
        read_R7: in std_ulogic;
        --! Writing `$PPUDATA` (@ref Ricoh_2C02_Signal_W7)
        write_W7: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_H_D "H0'"
        h0_delayed_H0_D: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BLNK
        blank_BLNK: in std_ulogic;
        --! The address pins A8-A13, from the @ref ppu_address_multiplexer
        address_high_PA: in std_ulogic_vector(13 downto 8);
        --! The ALE pin (@ref Ricoh_2C02_Signal_ALE). The die makes it
        --! inverted, as `/ALE`.
        address_latch_ALE: out std_ulogic;
        --! Read from VRAM: the `/RD` pin, inverted (@ref Ricoh_2C02_Signal_VRAM_RD)
        read_RD: out std_ulogic;
        --! Write to VRAM: the `/WR` pin, inverted (@ref Ricoh_2C02_Signal_VRAM_WR)
        write_WR: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_DB_PAR
        data_to_address_DB_PAR: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_PD_RB
        data_to_read_buffer_PD_RB: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_TSTEP
        tile_step_TSTEP: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_TH_MUX
        palette_access_TH_MUX: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_XRB
        disconnect_read_buffer_XRB: out std_ulogic;
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity vram_controller;

architecture rtl of vram_controller is
    --! The write flip-flop: set by a `$PPUDATA` write, cleared by the delay line
    signal write_pending: std_ulogic := '0';
    --! The write delay line, alternating PCLK and `/PCLK` latches
    signal write_delay: std_ulogic_vector(1 to 5) := (others => '0');
    --! The read flip-flop: set by a `$PPUDATA` read, cleared by the delay line
    signal read_pending: std_ulogic := '0';
    --! The read delay line, alternating PCLK and `/PCLK` latches
    signal read_delay: std_ulogic_vector(1 to 5) := (others => '0');

    --! BLNK, H0' and DB/PAR, latched during PCLK
    signal blank: std_ulogic := '1';
    signal h0_delayed: std_ulogic := '0';
    signal step_after_write: std_ulogic := '0';

    signal write_ended: std_ulogic;
    signal read_ended: std_ulogic;
    signal db_par: std_ulogic;
    signal pd_rb: std_ulogic;
    signal palette: std_ulogic;
begin
    write_ended <= write_pending and not write_W7;
    read_ended <= read_pending and not read_R7;

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if pclk = '1' then
                write_delay(1) <= write_ended;
                write_delay(3) <= write_delay(2);
                write_delay(5) <= write_delay(4);
                read_delay(1) <= read_ended;
                read_delay(3) <= read_delay(2);
                read_delay(5) <= read_delay(4);
                blank <= blank_BLNK;
                h0_delayed <= h0_delayed_H0_D;
                step_after_write <= db_par;
            end if;
            if n_pclk = '1' then
                write_delay(2) <= write_delay(1);
                write_delay(4) <= write_delay(3);
                read_delay(2) <= read_delay(1);
                read_delay(4) <= read_delay(3);
            end if;

            -- The strobe sets each flip-flop, and wins over the clear
            if write_W7 = '1' then
                write_pending <= '1';
            elsif write_delay(4) = '1' then
                write_pending <= '0';
            end if;
            if read_R7 = '1' then
                read_pending <= '1';
            elsif read_delay(4) = '1' then
                read_pending <= '0';
            end if;
        end if;
    end process;

    -- Each pulse starts when its stage of the delay line rises, and ends
    -- when the next stage, half a dot or a dot later, does
    db_par <= write_delay(4) and not write_delay(2);
    pd_rb <= read_delay(5) and not read_delay(3);

    palette <= blank and address_high_PA(8) and address_high_PA(9) and address_high_PA(10)
        and address_high_PA(11) and address_high_PA(12) and address_high_PA(13);

    address_latch_ALE <= (pclk and not h0_delayed_H0_D and not blank_BLNK)
        or (write_delay(3) and not write_delay(5))
        or (read_delay(3) and not read_delay(5));
    read_RD <= (h0_delayed and not blank_BLNK) or pd_rb;
    write_WR <= db_par and not palette;
    data_to_address_DB_PAR <= db_par;
    data_to_read_buffer_PD_RB <= pd_rb;
    tile_step_TSTEP <= step_after_write or pd_rb;
    palette_access_TH_MUX <= palette;
    disconnect_read_buffer_XRB <= not (read_R7 and not palette);
end architecture rtl;
