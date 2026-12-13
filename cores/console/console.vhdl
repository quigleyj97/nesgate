library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief A whole NES: the @ref motherboard with a cartridge plugged in
--! @details This entity plugs a cartridge board into the motherboard's
--! cartridge connector. The `mapper` generic picks the board, by its iNES
--! mapper number:
--!
--! | `mapper` | Board | Its generics |
--! |---|---|---|
--! | 0 | @ref nrom | `nrom_256`, `horizontal_mirroring` |
--! | 1 | @ref sxrom (MMC1) | `prg_ram_size`, `chr_ram`, `prg_rom_512k`, `prg_unbanked` |
--!
--! The other boards' generics are ignored. The cartridge's ROMs are outside
--! this entity (see @ref nrom): it puts their addresses out and takes their
--! bytes in, so the same console can run any game on the board. The
--! cartridge's RAMs are in the board. The controller ports, video and audio
--! are the motherboard's.
entity console is
    generic(
        --! The cartridge's iNES mapper number: 0 (NROM) or 1 (SxROM)
        mapper: natural range 0 to 1 := 0;
        --! The cartridge is NROM-256 (32 KiB of PRG ROM), not NROM-128 (16 KiB)
        nrom_256: boolean := true;
        --! NROM's mirroring pad: false for vertical mirroring, true for
        --! horizontal (see @ref nrom)
        horizontal_mirroring: boolean := false;
        --! SxROM's PRG RAM, in bytes (see @ref sxrom)
        prg_ram_size: natural := 8192;
        --! SxROM's CHR is 8 KiB of RAM, not ROM
        chr_ram: boolean := false;
        --! SxROM's PRG ROM is 512 KiB (SUROM and SXROM)
        prg_rom_512k: boolean := false;
        --! SxROM's PRG ROM is 32 KiB and isn't banked (SEROM, SHROM, SH1ROM)
        prg_unbanked: boolean := false
    );
    port(
        --! @ref metaclock: at least one cycle per half of `CLK`
        metaclock: in std_ulogic;
        --! The master clock
        clock_CLK: in std_ulogic;
        --! The reset button: low to hold the console in reset
        reset_button_n: in std_ulogic;

        -- #region Controller ports
        --! `OUT0`-`OUT2`. `OUT0` is the controllers' strobe.
        out_pins_OUT: out std_ulogic_vector(2 downto 0);
        --! Controller port 1's clock
        controller_1_clock: out std_ulogic;
        --! Controller port 2's clock
        controller_2_clock: out std_ulogic;
        --! Controller port 1's D0, D3 and D4 lines (bits 0, 3 and 4; see
        --! @ref motherboard)
        controller_1_data: in std_ulogic_vector(4 downto 0);
        --! Controller port 2's D0, D3 and D4 lines
        controller_2_data: in std_ulogic_vector(4 downto 0);
        -- #endregion

        -- #region Cartridge ROMs
        --! The PRG ROM's address. A ROM too small for the upper bits ignores
        --! them, and NROM leaves them clear.
        prg_rom_address: out std_ulogic_vector(18 downto 0);
        --! The PRG ROM's byte at `prg_rom_address`
        prg_rom_data: in std_ulogic_vector(7 downto 0);
        --! The CHR ROM's address, like the PRG ROM's
        chr_rom_address: out std_ulogic_vector(16 downto 0);
        --! The CHR ROM's byte at `chr_rom_address`
        chr_rom_data: in std_ulogic_vector(7 downto 0);
        -- #endregion

        -- #region Video and audio
        --! The PPU's DAC level (see @ref ricoh_2c02)
        dac_level_L: out std_ulogic_vector(9 downto 0);
        --! The PPU's emphasis attenuation (see @ref ricoh_2c02)
        tint_TINT: out std_ulogic;
        --! The colour of the dot being output (see @ref ricoh_2c02)
        pixel_color: out std_ulogic_vector(5 downto 0);
        --! The dot shows `pixel_color` (see @ref ricoh_2c02)
        pixel_POUT: out std_ulogic;
        --! Square 0's output
        output_SQA: out std_ulogic_vector(3 downto 0);
        --! Square 1's output
        output_SQB: out std_ulogic_vector(3 downto 0);
        --! The triangle's output
        output_TRI: out std_ulogic_vector(3 downto 0);
        --! The noise channel's output
        output_RND: out std_ulogic_vector(3 downto 0);
        --! The DMC's output
        output_DMC: out std_ulogic_vector(6 downto 0)
        -- #endregion
    );
end entity console;

architecture rtl of console is
    component motherboard is
        port(
            metaclock: in std_ulogic;
            clock_CLK: in std_ulogic;
            reset_button_n: in std_ulogic;
            out_pins_OUT: out std_ulogic_vector(2 downto 0);
            controller_1_clock: out std_ulogic;
            controller_2_clock: out std_ulogic;
            controller_1_data: in std_ulogic_vector(4 downto 0);
            controller_2_data: in std_ulogic_vector(4 downto 0);
            cart_cpu_address: out std_ulogic_vector(14 downto 0);
            cart_n_ROMSEL: out std_ulogic;
            cart_M2: out std_ulogic;
            cart_read_not_write_R_NOT_W: out std_ulogic;
            cart_cpu_data: out std_ulogic_vector(7 downto 0);
            cart_cpu_data_in: in std_ulogic_vector(7 downto 0);
            cart_cpu_data_enable: in std_ulogic;
            cart_n_IRQ: in std_ulogic;
            cart_ppu_address: out std_ulogic_vector(13 downto 0);
            cart_n_PA13: out std_ulogic;
            cart_n_RD: out std_ulogic;
            cart_n_WR: out std_ulogic;
            cart_ppu_data: out std_ulogic_vector(7 downto 0);
            cart_ppu_data_in: in std_ulogic_vector(7 downto 0);
            cart_ppu_data_enable: in std_ulogic;
            cart_CIRAM_A10: in std_ulogic;
            cart_CIRAM_n_CE: in std_ulogic;
            dac_level_L: out std_ulogic_vector(9 downto 0);
            tint_TINT: out std_ulogic;
            pixel_color: out std_ulogic_vector(5 downto 0);
            pixel_POUT: out std_ulogic;
            output_SQA: out std_ulogic_vector(3 downto 0);
            output_SQB: out std_ulogic_vector(3 downto 0);
            output_TRI: out std_ulogic_vector(3 downto 0);
            output_RND: out std_ulogic_vector(3 downto 0);
            output_DMC: out std_ulogic_vector(6 downto 0)
        );
    end component;
    component nrom is
        generic(
            nrom_256: boolean := true;
            horizontal_mirroring: boolean := false
        );
        port(
            cpu_address: in std_ulogic_vector(14 downto 0);
            n_ROMSEL: in std_ulogic;
            cpu_data_out: out std_ulogic_vector(7 downto 0);
            cpu_data_enable: out std_ulogic;
            n_IRQ: out std_ulogic;
            ppu_address: in std_ulogic_vector(13 downto 0);
            n_PA13: in std_ulogic;
            n_RD: in std_ulogic;
            ppu_data_out: out std_ulogic_vector(7 downto 0);
            ppu_data_enable: out std_ulogic;
            CIRAM_A10: out std_ulogic;
            CIRAM_n_CE: out std_ulogic;
            prg_rom_address: out std_ulogic_vector(14 downto 0);
            prg_rom_data: in std_ulogic_vector(7 downto 0);
            chr_rom_address: out std_ulogic_vector(12 downto 0);
            chr_rom_data: in std_ulogic_vector(7 downto 0)
        );
    end component;
    component sxrom is
        generic(
            prg_ram_size: natural := 8192;
            chr_ram: boolean := false;
            prg_rom_512k: boolean := false;
            prg_unbanked: boolean := false
        );
        port(
            metaclock: in std_ulogic;
            cpu_address: in std_ulogic_vector(14 downto 0);
            n_ROMSEL: in std_ulogic;
            clock_M2: in std_ulogic;
            read_not_write_R_NOT_W: in std_ulogic;
            cpu_data_in: in std_ulogic_vector(7 downto 0);
            cpu_data_out: out std_ulogic_vector(7 downto 0);
            cpu_data_enable: out std_ulogic;
            n_IRQ: out std_ulogic;
            ppu_address: in std_ulogic_vector(13 downto 0);
            n_PA13: in std_ulogic;
            n_RD: in std_ulogic;
            n_WR: in std_ulogic;
            ppu_data_in: in std_ulogic_vector(7 downto 0);
            ppu_data_out: out std_ulogic_vector(7 downto 0);
            ppu_data_enable: out std_ulogic;
            CIRAM_A10: out std_ulogic;
            CIRAM_n_CE: out std_ulogic;
            prg_rom_address: out std_ulogic_vector(18 downto 0);
            prg_rom_data: in std_ulogic_vector(7 downto 0);
            chr_rom_address: out std_ulogic_vector(16 downto 0);
            chr_rom_data: in std_ulogic_vector(7 downto 0)
        );
    end component;
    for board: motherboard use entity work.motherboard;
    for nrom_board: nrom use entity work.nrom;
    for sxrom_board: sxrom use entity work.sxrom;

    -- #region Cartridge connector
    signal cpu_address: std_ulogic_vector(14 downto 0);
    signal n_ROMSEL, clock_M2, read_not_write_R_NOT_W: std_ulogic;
    --! The CPU's data bus, as the board resolves it
    signal cpu_data: std_ulogic_vector(7 downto 0);
    --! The CPU's data bus, as the cartridge drives it
    signal cpu_data_out: std_ulogic_vector(7 downto 0);
    signal cpu_data_enable: std_ulogic;
    signal n_IRQ: std_ulogic;
    signal ppu_address: std_ulogic_vector(13 downto 0);
    signal n_PA13, n_RD, n_WR: std_ulogic;
    --! The AD bus, as the board resolves it
    signal ppu_data: std_ulogic_vector(7 downto 0);
    --! The AD bus, as the cartridge drives it
    signal ppu_data_out: std_ulogic_vector(7 downto 0);
    signal ppu_data_enable: std_ulogic;
    signal CIRAM_A10, CIRAM_n_CE: std_ulogic;
    -- #endregion

    -- #region Each board's outputs
    -- Both boards are always here, and `mapper` picks one's outputs. Synthesis
    -- removes the other. (Copra can't write stubs for `if ... generate`.)
    signal nrom_cpu_data_out, nrom_ppu_data_out: std_ulogic_vector(7 downto 0);
    signal nrom_cpu_data_enable, nrom_ppu_data_enable: std_ulogic;
    signal nrom_n_IRQ, nrom_CIRAM_A10, nrom_CIRAM_n_CE: std_ulogic;
    signal nrom_prg_rom_address: std_ulogic_vector(14 downto 0);
    signal nrom_chr_rom_address: std_ulogic_vector(12 downto 0);
    signal sxrom_cpu_data_out, sxrom_ppu_data_out: std_ulogic_vector(7 downto 0);
    signal sxrom_cpu_data_enable, sxrom_ppu_data_enable: std_ulogic;
    signal sxrom_n_IRQ, sxrom_CIRAM_A10, sxrom_CIRAM_n_CE: std_ulogic;
    signal sxrom_prg_rom_address: std_ulogic_vector(18 downto 0);
    signal sxrom_chr_rom_address: std_ulogic_vector(16 downto 0);
    -- #endregion
begin
    board: motherboard
        port map(
            metaclock => metaclock,
            clock_CLK => clock_CLK,
            reset_button_n => reset_button_n,
            out_pins_OUT => out_pins_OUT,
            controller_1_clock => controller_1_clock,
            controller_2_clock => controller_2_clock,
            controller_1_data => controller_1_data,
            controller_2_data => controller_2_data,
            cart_cpu_address => cpu_address,
            cart_n_ROMSEL => n_ROMSEL,
            cart_M2 => clock_M2,
            cart_read_not_write_R_NOT_W => read_not_write_R_NOT_W,
            cart_cpu_data => cpu_data,
            cart_cpu_data_in => cpu_data_out,
            cart_cpu_data_enable => cpu_data_enable,
            cart_n_IRQ => n_IRQ,
            cart_ppu_address => ppu_address,
            cart_n_PA13 => n_PA13,
            cart_n_RD => n_RD,
            cart_n_WR => n_WR,
            cart_ppu_data => ppu_data,
            cart_ppu_data_in => ppu_data_out,
            cart_ppu_data_enable => ppu_data_enable,
            cart_CIRAM_A10 => CIRAM_A10,
            cart_CIRAM_n_CE => CIRAM_n_CE,
            dac_level_L => dac_level_L,
            tint_TINT => tint_TINT,
            pixel_color => pixel_color,
            pixel_POUT => pixel_POUT,
            output_SQA => output_SQA,
            output_SQB => output_SQB,
            output_TRI => output_TRI,
            output_RND => output_RND,
            output_DMC => output_DMC
        );

    nrom_board: nrom
        generic map(
            nrom_256 => nrom_256,
            horizontal_mirroring => horizontal_mirroring
        )
        port map(
            cpu_address => cpu_address,
            n_ROMSEL => n_ROMSEL,
            cpu_data_out => nrom_cpu_data_out,
            cpu_data_enable => nrom_cpu_data_enable,
            n_IRQ => nrom_n_IRQ,
            ppu_address => ppu_address,
            n_PA13 => n_PA13,
            n_RD => n_RD,
            ppu_data_out => nrom_ppu_data_out,
            ppu_data_enable => nrom_ppu_data_enable,
            CIRAM_A10 => nrom_CIRAM_A10,
            CIRAM_n_CE => nrom_CIRAM_n_CE,
            prg_rom_address => nrom_prg_rom_address,
            prg_rom_data => prg_rom_data,
            chr_rom_address => nrom_chr_rom_address,
            chr_rom_data => chr_rom_data
        );

    sxrom_board: sxrom
        generic map(
            prg_ram_size => prg_ram_size,
            chr_ram => chr_ram,
            prg_rom_512k => prg_rom_512k,
            prg_unbanked => prg_unbanked
        )
        port map(
            metaclock => metaclock,
            cpu_address => cpu_address,
            n_ROMSEL => n_ROMSEL,
            clock_M2 => clock_M2,
            read_not_write_R_NOT_W => read_not_write_R_NOT_W,
            cpu_data_in => cpu_data,
            cpu_data_out => sxrom_cpu_data_out,
            cpu_data_enable => sxrom_cpu_data_enable,
            n_IRQ => sxrom_n_IRQ,
            ppu_address => ppu_address,
            n_PA13 => n_PA13,
            n_RD => n_RD,
            n_WR => n_WR,
            ppu_data_in => ppu_data,
            ppu_data_out => sxrom_ppu_data_out,
            ppu_data_enable => sxrom_ppu_data_enable,
            CIRAM_A10 => sxrom_CIRAM_A10,
            CIRAM_n_CE => sxrom_CIRAM_n_CE,
            prg_rom_address => sxrom_prg_rom_address,
            prg_rom_data => prg_rom_data,
            chr_rom_address => sxrom_chr_rom_address,
            chr_rom_data => chr_rom_data
        );

    -- #region The board that's plugged in
    cpu_data_out <= sxrom_cpu_data_out when mapper = 1 else nrom_cpu_data_out;
    cpu_data_enable <= sxrom_cpu_data_enable when mapper = 1 else nrom_cpu_data_enable;
    n_IRQ <= sxrom_n_IRQ when mapper = 1 else nrom_n_IRQ;
    ppu_data_out <= sxrom_ppu_data_out when mapper = 1 else nrom_ppu_data_out;
    ppu_data_enable <= sxrom_ppu_data_enable when mapper = 1 else nrom_ppu_data_enable;
    CIRAM_A10 <= sxrom_CIRAM_A10 when mapper = 1 else nrom_CIRAM_A10;
    CIRAM_n_CE <= sxrom_CIRAM_n_CE when mapper = 1 else nrom_CIRAM_n_CE;
    prg_rom_address <= sxrom_prg_rom_address when mapper = 1 else "0000" & nrom_prg_rom_address;
    chr_rom_address <= sxrom_chr_rom_address when mapper = 1 else "0000" & nrom_chr_rom_address;
    -- #endregion
end architecture rtl;
