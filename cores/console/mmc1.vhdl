library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The MMC1, Nintendo's mapper chip on the SxROM cartridge boards
--! (see @ref sxrom)
--! @details The MMC1 switches banks by driving the upper address lines of
--! the cartridge's ROMs and RAMs. It has four 5-bit registers, but only two
--! of the data bus's lines (D0 and D7), so the CPU loads them serially.
--!
--! **Loading.** Any write to `$8000`-`$FFFF` goes to the load register:
--!
--! - With D7 clear, it shifts D0 in, least significant bit first. The fifth
--!   write copies the five bits into the register A13 and A14 select on
--!   that write, and empties the load register. The address doesn't matter
--!   on the first four.
--! - With D7 set, it empties the load register and sets control bits 2 and
--!   3, so the last bank is at `$C000`.
--!
--! A write in the cycle right after another one doesn't shift, so a
--! read-modify-write instruction, which writes twice, only shifts once. Its
--! D7 still counts.
--!
--! | Address | Register | Bits |
--! |---|---|---|
--! | `$8000`-`$9FFF` | Control | `CPPMM`: CHR mode, PRG mode, mirroring |
--! | `$A000`-`$BFFF` | CHR bank 0 | 4 KiB bank at PPU `$0000` (or 8 KiB, at `$0000`-`$1FFF`) |
--! | `$C000`-`$DFFF` | CHR bank 1 | 4 KiB bank at PPU `$1000` |
--! | `$E000`-`$FFFF` | PRG bank | `RPPPP`: PRG RAM disable, 16 KiB bank |
--!
--! **PRG mode** (control bits 3 and 2):
--!
--! | Mode | `$8000`-`$BFFF` | `$C000`-`$FFFF` |
--! |---|---|---|
--! | 0, 1 | The PRG bank, with its low bit clear | With its low bit set |
--! | 2 | Bank 0 | The PRG bank |
--! | 3 | The PRG bank | Bank 15 |
--!
--! **CHR mode** (control bit 4): clear for one 8 KiB bank, from CHR bank 0
--! without its low bit, or set for two 4 KiB banks.
--!
--! **Mirroring** (control bits 1 and 0): 0 and 1 show one screen, the
--! nametable RAM's first or second half, 2 is vertical mirroring and 3
--! horizontal.
--!
--! This is the MMC1B, the common revision. The MMC1A (iNES mapper 155) has no
--! PRG RAM disable.
--!
--! **Timing.** The chip takes a write as `M2` falls. Here, the pins are
--! latched on every @ref metaclock edge while the write lasts, so the last
--! value sticks, as in the motherboard's RAMs (see @ref motherboard), and
--! the registers change on the first edge after `M2` falls.
--!
--! **Reset.** The chip has no reset pin, so the console's reset button
--! leaves the registers alone, and games write a byte with D7 set when they
--! start. It powers on here in PRG mode 3, as most real ones do, with
--! everything else clear.
entity mmc1 is
    port(
        --! @ref metaclock
        metaclock: in std_ulogic;

        -- #region CPU side
        --! `M2`
        clock_M2: in std_ulogic;
        --! `/ROMSEL`: low while the CPU accesses `$8000`-`$FFFF`
        n_ROMSEL: in std_ulogic;
        --! R/W
        read_not_write_R_NOT_W: in std_ulogic;
        --! CPU A13 and A14
        cpu_address: in std_ulogic_vector(14 downto 13);
        --! CPU D0
        data_D0: in std_ulogic;
        --! CPU D7
        data_D7: in std_ulogic;
        --! PRG ROM A14-A17
        prg_address: out std_ulogic_vector(17 downto 14);
        --! PRG ROM `/CE`: low while the CPU reads `$8000`-`$FFFF`. Writes
        --! don't select the ROM, so there are no bus conflicts.
        prg_rom_n_CE: out std_ulogic;
        --! PRG RAM `CE`: high while the CPU accesses `$6000`-`$7FFF`, unless
        --! the PRG bank register's bit 4 disables it
        prg_ram_CE: out std_ulogic;
        -- #endregion

        -- #region PPU side
        --! PA10-PA12
        ppu_address: in std_ulogic_vector(12 downto 10);
        --! CHR A12-A16. Boards with 8 KiB of CHR use A13-A16 for other things
        --! (see @ref sxrom).
        chr_address: out std_ulogic_vector(16 downto 12);
        --! `CIRAM A10`
        CIRAM_A10: out std_ulogic
        -- #endregion
    );
end entity mmc1;

architecture rtl of mmc1 is
    --! An empty load register. Its 1 reaches bit 0 after four shifts, which
    --! marks the next write as the fifth.
    constant EMPTY: std_ulogic_vector(4 downto 0) := "10000";

    -- #region Registers
    signal load_register: std_ulogic_vector(4 downto 0) := EMPTY;
    signal control: std_ulogic_vector(4 downto 0) := "01100";
    signal chr_bank_0: std_ulogic_vector(4 downto 0) := (others => '0');
    signal chr_bank_1: std_ulogic_vector(4 downto 0) := (others => '0');
    signal prg_bank: std_ulogic_vector(4 downto 0) := (others => '0');
    -- #endregion

    -- #region The write in progress
    --! `M2`, a metaclock ago
    signal last_M2: std_ulogic := '0';
    --! This cycle is a write to `$8000`-`$FFFF`
    signal writing: std_ulogic := '0';
    --! The last cycle was one too
    signal wrote_last_cycle: std_ulogic := '0';
    signal write_select: std_ulogic_vector(14 downto 13) := (others => '0');
    signal write_D0, write_D7: std_ulogic := '0';
    -- #endregion
begin
    -- #region Loading the registers
    process(metaclock)
        variable loaded: std_ulogic_vector(4 downto 0);
    begin
        if rising_edge(metaclock) then
            last_M2 <= clock_M2;
            if n_ROMSEL = '0' and read_not_write_R_NOT_W = '0' then
                writing <= '1';
                write_select <= cpu_address;
                write_D0 <= data_D0;
                write_D7 <= data_D7;
            elsif clock_M2 = '0' and last_M2 = '1' then
                -- The cycle is over
                writing <= '0';
                wrote_last_cycle <= writing;
                if writing = '1' and write_D7 = '1' then
                    load_register <= EMPTY;
                    control(3 downto 2) <= "11";
                elsif writing = '1' and wrote_last_cycle = '0' then
                    loaded := write_D0 & load_register(4 downto 1);
                    if load_register(0) = '0' then
                        load_register <= loaded;
                    else
                        load_register <= EMPTY;
                        case write_select is
                            when "00" => control <= loaded;
                            when "01" => chr_bank_0 <= loaded;
                            when "10" => chr_bank_1 <= loaded;
                            when others => prg_bank <= loaded;
                        end case;
                    end if;
                end if;
            end if;
        end if;
    end process;
    -- #endregion

    -- #region PRG
    process(control, prg_bank, cpu_address)
    begin
        if control(3) = '0' then
            -- 32 KiB
            prg_address <= prg_bank(3 downto 1) & cpu_address(14);
        elsif cpu_address(14) = control(2) then
            -- The fixed half: bank 0 at $8000 in mode 2, 15 at $C000 in 3
            prg_address <= (others => control(2));
        else
            prg_address <= prg_bank(3 downto 0);
        end if;
    end process;

    prg_rom_n_CE <= n_ROMSEL or not read_not_write_R_NOT_W;
    -- With M2 high, /ROMSEL high means A15 is low
    prg_ram_CE <= clock_M2 and n_ROMSEL and cpu_address(14) and cpu_address(13) and not prg_bank(4);
    -- #endregion

    -- #region CHR and nametables
    chr_address <= chr_bank_0(4 downto 1) & ppu_address(12) when control(4) = '0'
        else chr_bank_0 when ppu_address(12) = '0'
        else chr_bank_1;

    with control(1 downto 0) select CIRAM_A10 <=
        '0' when "00",
        '1' when "01",
        ppu_address(10) when "10",
        ppu_address(11) when others;
    -- #endregion
end architecture rtl;
