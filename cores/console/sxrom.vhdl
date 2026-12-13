library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

--! @file
--! @brief SxROM (iNES mapper 1): the cartridge boards with an @ref mmc1
--! @details Nintendo made many boards around the MMC1 (SNROM, SLROM, SUROM
--! and so on). They differ in their ROMs and RAMs, and in what they use the
--! MMC1's CHR lines for. This entity is all of them, by its generics:
--!
--! - **PRG ROM**, up to 256 KiB, or 512 KiB on SUROM and SXROM, at CPU
--!   `$8000`-`$FFFF`, in two 16 KiB banks or one of 32 KiB. Only reads
--!   select it, so there are no bus conflicts.
--! - **PRG RAM**, none or 8 to 32 KiB, at CPU `$6000`-`$7FFF`. While it's
--!   disabled, or if there isn't any, `$6000`-`$7FFF` is open bus. The
--!   battery some boards keep it alive with isn't modeled: it starts zeroed
--!   at power-on, and survives the reset button.
--! - **CHR**, at PPU `$0000`-`$1FFF`: up to 128 KiB of ROM, or 8 KiB of RAM,
--!   in two 4 KiB banks or one of 8 KiB.
--! - **Nametables.** `CIRAM /CE` is `/PA13`, and the MMC1 drives `CIRAM A10`,
--!   so games choose the mirroring.
--! - `/IRQ` isn't connected.
--!
--! **Spare CHR lines.** CHR RAM is only on the MMC1's CHR A12, which leaves
--! A13-A16 (the CHR bank registers' bits 1-4) for the board to use:
--!
--! | Board | PRG ROM | PRG RAM | CHR | Spare lines |
--! |---|---|---|---|---|
--! | SNROM | 256 KiB | 8 KiB | RAM | A16 high disables the PRG RAM |
--! | SOROM | 256 KiB | 16 KiB | RAM | A15 is PRG RAM A13 |
--! | SUROM | 512 KiB | 8 KiB | RAM | A16 is PRG ROM A18 |
--! | SXROM | 512 KiB | 32 KiB | RAM | A16 is PRG ROM A18, A15 and A14 are PRG RAM A14 and A13 |
--! | SZROM | 256 KiB | 16 KiB | ROM, up to 64 KiB | A16 is PRG RAM A13 |
--! | Others | 256 KiB | 8 KiB or none | Either | None |
--!
--! In 4 KiB CHR mode the MMC1 picks the bank register by PA12, so if the two
--! registers' spare bits differ, the PRG ROM and RAM switch banks as the PPU
--! fetches, as on the real boards. Games set them both alike.
--!
--! SEROM, SHROM and SH1ROM have 32 KiB of PRG ROM with the CPU's A14
--! straight on it, so it isn't banked (`prg_unbanked`, NES 2.0 submapper 5).
--!
--! The ROMs' contents live outside this entity, as with @ref nrom. A ROM
--! smaller than its address port ignores the upper bits, like a chip
--! without those pins. The RAMs are inside, and read and store on the
--! @ref metaclock as the motherboard's do (see @ref motherboard).
entity sxrom is
    generic(
        --! PRG RAM, in bytes: 0, 8192, 16384 or 32768
        prg_ram_size: natural := 8192;
        --! The CHR is 8 KiB of RAM, not ROM
        chr_ram: boolean := false;
        --! The PRG ROM is 512 KiB, with A18 on the MMC1's CHR A16 (needs CHR
        --! RAM)
        prg_rom_512k: boolean := false;
        --! The PRG ROM is 32 KiB, and its A14 is the CPU's
        prg_unbanked: boolean := false
    );
    port(
        --! @ref metaclock
        metaclock: in std_ulogic;

        -- #region Cartridge connector, CPU side
        --! CPU A0-A14
        cpu_address: in std_ulogic_vector(14 downto 0);
        --! `/ROMSEL`: low while the CPU accesses `$8000`-`$FFFF`
        n_ROMSEL: in std_ulogic;
        --! `M2`
        clock_M2: in std_ulogic;
        --! The CPU's R/W
        read_not_write_R_NOT_W: in std_ulogic;
        --! The CPU's data bus, as the board resolves it
        cpu_data_in: in std_ulogic_vector(7 downto 0);
        --! The CPU's data bus, as the cartridge drives it: all ones when
        --! released
        cpu_data_out: out std_ulogic_vector(7 downto 0);
        --! High while the cartridge drives the data bus
        cpu_data_enable: out std_ulogic;
        --! `/IRQ`: not connected, so always released
        n_IRQ: out std_ulogic;
        -- #endregion

        -- #region Cartridge connector, PPU side
        --! PA0-PA13
        ppu_address: in std_ulogic_vector(13 downto 0);
        --! `/PA13`
        n_PA13: in std_ulogic;
        --! The PPU's `/RD`
        n_RD: in std_ulogic;
        --! The PPU's `/WR`
        n_WR: in std_ulogic;
        --! The AD bus, as the board resolves it
        ppu_data_in: in std_ulogic_vector(7 downto 0);
        --! The AD bus, as the CHR drives it: all ones when released
        ppu_data_out: out std_ulogic_vector(7 downto 0);
        --! High while the CHR drives the AD bus
        ppu_data_enable: out std_ulogic;
        --! `CIRAM A10`
        CIRAM_A10: out std_ulogic;
        --! `CIRAM /CE`
        CIRAM_n_CE: out std_ulogic;
        -- #endregion

        -- #region ROMs
        --! The PRG ROM's address
        prg_rom_address: out std_ulogic_vector(18 downto 0);
        --! The PRG ROM's byte at `prg_rom_address`
        prg_rom_data: in std_ulogic_vector(7 downto 0);
        --! The CHR ROM's address
        chr_rom_address: out std_ulogic_vector(16 downto 0);
        --! The CHR ROM's byte at `chr_rom_address`. Ignored with CHR RAM.
        chr_rom_data: in std_ulogic_vector(7 downto 0)
        -- #endregion
    );
end entity sxrom;

architecture rtl of sxrom is
    component mmc1 is
        port(
            metaclock: in std_ulogic;
            clock_M2: in std_ulogic;
            n_ROMSEL: in std_ulogic;
            read_not_write_R_NOT_W: in std_ulogic;
            cpu_address: in std_ulogic_vector(14 downto 13);
            data_D0: in std_ulogic;
            data_D7: in std_ulogic;
            prg_address: out std_ulogic_vector(17 downto 14);
            prg_rom_n_CE: out std_ulogic;
            prg_ram_CE: out std_ulogic;
            ppu_address: in std_ulogic_vector(12 downto 10);
            chr_address: out std_ulogic_vector(16 downto 12);
            CIRAM_A10: out std_ulogic
        );
    end component;
    for mapper: mmc1 use entity work.mmc1;

    --! A RAM's depth. VHDL has no empty memories, so a missing RAM has one
    --! byte, which is never selected and synthesizes to nothing.
    function depth(fitted: boolean; size: natural) return positive is
    begin
        if fitted then
            return size;
        end if;
        return 1;
    end function;

    constant HAS_PRG_RAM: boolean := prg_ram_size > 0;
    constant PRG_RAM_DEPTH: positive := depth(HAS_PRG_RAM, prg_ram_size);
    constant CHR_RAM_DEPTH: positive := depth(chr_ram, 8192);
    --! SNROM: the MMC1's CHR A16 is on the PRG RAM's other enable
    constant CHR_A16_DISABLES_PRG_RAM: boolean := chr_ram and prg_ram_size = 8192 and not prg_rom_512k;

    -- #region MMC1 outputs
    signal prg_address: std_ulogic_vector(17 downto 14);
    signal prg_rom_n_CE: std_ulogic;
    signal prg_ram_CE: std_ulogic;
    signal chr_address: std_ulogic_vector(16 downto 12);
    -- #endregion

    type ram_type is array(natural range <>) of std_ulogic_vector(7 downto 0);

    -- #region PRG RAM
    signal prg_ram: ram_type(0 to PRG_RAM_DEPTH - 1) := (others => (others => '0'));
    signal prg_ram_address: std_ulogic_vector(14 downto 0);
    --! The PRG RAM's output, read every metaclock
    signal prg_ram_data: std_ulogic_vector(7 downto 0) := (others => '0');
    signal prg_ram_selected: std_ulogic;
    signal prg_rom_drives, prg_ram_drives: std_ulogic;
    -- #endregion

    -- #region CHR
    signal chr_ram_cells: ram_type(0 to CHR_RAM_DEPTH - 1) := (others => (others => '0'));
    --! The CHR RAM's output, read every metaclock
    signal chr_ram_data: std_ulogic_vector(7 downto 0) := (others => '0');
    signal chr_data: std_ulogic_vector(7 downto 0);
    signal chr_drives: std_ulogic;
    -- #endregion
begin
    assert prg_ram_size = 0 or prg_ram_size = 8192 or prg_ram_size = 16384 or prg_ram_size = 32768
        report "SxROM boards have 0, 8, 16 or 32 KiB of PRG RAM" severity failure;
    assert prg_ram_size /= 32768 or chr_ram
        report "32 KiB of PRG RAM needs the CHR lines that CHR RAM leaves spare" severity failure;
    assert not prg_rom_512k or chr_ram
        report "512 KiB of PRG ROM needs the CHR line that CHR RAM leaves spare" severity failure;

    mapper: mmc1
        port map(
            metaclock => metaclock,
            clock_M2 => clock_M2,
            n_ROMSEL => n_ROMSEL,
            read_not_write_R_NOT_W => read_not_write_R_NOT_W,
            cpu_address => cpu_address(14 downto 13),
            data_D0 => cpu_data_in(0),
            data_D7 => cpu_data_in(7),
            prg_address => prg_address,
            prg_rom_n_CE => prg_rom_n_CE,
            prg_ram_CE => prg_ram_CE,
            ppu_address => ppu_address(12 downto 10),
            chr_address => chr_address,
            CIRAM_A10 => CIRAM_A10
        );

    -- #region PRG ROM
    prg_rom_address(13 downto 0) <= cpu_address(13 downto 0);
    prg_rom_address(17 downto 14) <= "000" & cpu_address(14) when prg_unbanked else prg_address;
    prg_rom_address(18) <= chr_address(16) when prg_rom_512k else '0';
    prg_rom_drives <= not prg_rom_n_CE;
    n_IRQ <= '1';
    -- #endregion

    -- #region PRG RAM
    prg_ram_address(12 downto 0) <= cpu_address(12 downto 0);
    prg_ram_address(14 downto 13) <=
        "00" when prg_ram_size <= 8192              -- One bank
        else chr_address(15 downto 14) when prg_ram_size = 32768 -- SXROM
        else '0' & chr_address(15) when chr_ram     -- SOROM
        else '0' & chr_address(16);                 -- SZROM

    prg_ram_selected <= '0' when not HAS_PRG_RAM
        else prg_ram_CE and not chr_address(16) when CHR_A16_DISABLES_PRG_RAM
        else prg_ram_CE;
    prg_ram_drives <= prg_ram_selected and read_not_write_R_NOT_W;

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if prg_ram_selected = '1' and read_not_write_R_NOT_W = '0' then
                prg_ram(to_integer(unsigned(prg_ram_address)) mod PRG_RAM_DEPTH) <= cpu_data_in;
            end if;
            prg_ram_data <= prg_ram(to_integer(unsigned(prg_ram_address)) mod PRG_RAM_DEPTH);
        end if;
    end process;
    -- #endregion

    cpu_data_out <= prg_rom_data when prg_rom_drives = '1'
        else prg_ram_data when prg_ram_drives = '1'
        else (others => '1');
    cpu_data_enable <= prg_rom_drives or prg_ram_drives;

    -- #region CHR
    chr_rom_address <= chr_address & ppu_address(11 downto 0);

    process(metaclock)
        variable address: natural range 0 to 8191;
    begin
        if rising_edge(metaclock) then
            address := to_integer(unsigned(std_ulogic_vector'(chr_address(12) & ppu_address(11 downto 0))));
            if chr_ram and ppu_address(13) = '0' and n_WR = '0' then
                chr_ram_cells(address mod CHR_RAM_DEPTH) <= ppu_data_in;
            end if;
            chr_ram_data <= chr_ram_cells(address mod CHR_RAM_DEPTH);
        end if;
    end process;

    chr_data <= chr_ram_data when chr_ram else chr_rom_data;
    chr_drives <= not ppu_address(13) and not n_RD;
    ppu_data_out <= chr_data when chr_drives = '1' else (others => '1');
    ppu_data_enable <= chr_drives;
    -- #endregion

    CIRAM_n_CE <= n_PA13;
end architecture rtl;
