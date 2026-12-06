library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief NROM (iNES mapper 0): a cartridge with fixed PRG and CHR ROM
--! @details NROM has no mapper logic, only traces from the cartridge
--! connector to its two ROMs:
--!
--! - **PRG ROM**, 16 KiB (NROM-128) or 32 KiB (NROM-256), at CPU
--!   `$8000`-`$FFFF`. It's on A0-A13, and A14 too on NROM-256. NROM-128's
--!   ROM has no A14, so it appears twice, at `$8000` and `$C000`. It's
--!   selected by `/ROMSEL`, and drives the data bus whenever it is, even
--!   during writes: NROM has bus conflicts, though there's no register for
--!   them to matter to.
--! - **CHR ROM**, 8 KiB, at PPU `$0000`-`$1FFF`. It's on PA0-PA12, its
--!   `/CE` is PA13 and its `/OE` the PPU's `/RD`.
--! - **Nametables.** `CIRAM /CE` is `/PA13`, so the console's nametable RAM
--!   fills PPU `$2000`-`$3FFF`. `CIRAM A10` is PA10 or PA11, by a solder
--!   pad, which sets the mirroring.
--! - `/IRQ` isn't connected, and there's no PRG RAM (except on Family
--!   BASIC's board, which isn't modeled).
--!
--! The ROMs' contents differ from game to game, so they live outside this
--! entity: it puts each ROM's address out and drives the bus with the byte
--! that comes back. Whatever holds them has to answer an address within a
--! metaclock cycle or two (see @ref motherboard).
entity nrom is
    generic(
        --! True for NROM-256 (32 KiB of PRG ROM), false for NROM-128 (16 KiB,
        --! mirrored)
        nrom_256: boolean := true;
        --! The mirroring pad: false for vertical mirroring (`CIRAM A10` is
        --! PA10, iNES flags 6 bit 0 set), true for horizontal mirroring
        --! (PA11, bit 0 clear)
        horizontal_mirroring: boolean := false
    );
    port(
        -- #region Cartridge connector, CPU side
        --! CPU A0-A14
        cpu_address: in std_ulogic_vector(14 downto 0);
        --! `/ROMSEL`: low while the CPU accesses `$8000`-`$FFFF`
        n_ROMSEL: in std_ulogic;
        --! The CPU's data bus, as the PRG ROM drives it: all ones when
        --! released
        cpu_data_out: out std_ulogic_vector(7 downto 0);
        --! High while the PRG ROM drives the data bus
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
        --! The AD bus, as the CHR ROM drives it: all ones when released
        ppu_data_out: out std_ulogic_vector(7 downto 0);
        --! High while the CHR ROM drives the AD bus
        ppu_data_enable: out std_ulogic;
        --! `CIRAM A10`
        CIRAM_A10: out std_ulogic;
        --! `CIRAM /CE`
        CIRAM_n_CE: out std_ulogic;
        -- #endregion

        -- #region ROMs
        --! The PRG ROM's address. Bit 14 is always clear on NROM-128.
        prg_rom_address: out std_ulogic_vector(14 downto 0);
        --! The PRG ROM's byte at `prg_rom_address`
        prg_rom_data: in std_ulogic_vector(7 downto 0);
        --! The CHR ROM's address
        chr_rom_address: out std_ulogic_vector(12 downto 0);
        --! The CHR ROM's byte at `chr_rom_address`
        chr_rom_data: in std_ulogic_vector(7 downto 0)
        -- #endregion
    );
end entity nrom;

architecture rtl of nrom is
    signal prg_selected, chr_selected: std_ulogic;
begin
    -- #region PRG ROM
    prg_rom_address(13 downto 0) <= cpu_address(13 downto 0);
    prg_rom_address(14) <= cpu_address(14) when nrom_256 else '0';
    prg_selected <= not n_ROMSEL;
    cpu_data_out <= prg_rom_data when prg_selected = '1' else (others => '1');
    cpu_data_enable <= prg_selected;
    n_IRQ <= '1';
    -- #endregion

    -- #region CHR ROM
    chr_rom_address <= ppu_address(12 downto 0);
    chr_selected <= not ppu_address(13) and not n_RD;
    ppu_data_out <= chr_rom_data when chr_selected = '1' else (others => '1');
    ppu_data_enable <= chr_selected;
    -- #endregion

    -- #region Nametables
    CIRAM_A10 <= ppu_address(11) when horizontal_mirroring else ppu_address(10);
    CIRAM_n_CE <= n_PA13;
    -- #endregion
end architecture rtl;
