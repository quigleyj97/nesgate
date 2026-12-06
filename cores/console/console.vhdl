library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief A whole NES: the @ref motherboard with an @ref nrom cartridge
--! plugged in
--! @details This entity plugs an NROM cartridge into the motherboard's
--! cartridge connector. The cartridge's ROMs are outside it (see
--! @ref nrom): it puts their addresses out and takes their bytes in, so the
--! same console can run any NROM game. The controller ports, video and
--! audio are the motherboard's.
entity console is
    generic(
        --! The cartridge is NROM-256 (32 KiB of PRG ROM), not NROM-128 (16 KiB)
        nrom_256: boolean := true;
        --! The cartridge's mirroring pad: false for vertical mirroring, true for
        --! horizontal (see @ref nrom)
        horizontal_mirroring: boolean := false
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
        --! The PRG ROM's address
        prg_rom_address: out std_ulogic_vector(14 downto 0);
        --! The PRG ROM's byte at `prg_rom_address`
        prg_rom_data: in std_ulogic_vector(7 downto 0);
        --! The CHR ROM's address
        chr_rom_address: out std_ulogic_vector(12 downto 0);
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
    for board: motherboard use entity work.motherboard;
    for cartridge: nrom use entity work.nrom;

    -- #region Cartridge connector
    signal cpu_address: std_ulogic_vector(14 downto 0);
    signal n_ROMSEL: std_ulogic;
    signal cpu_data_out: std_ulogic_vector(7 downto 0);
    signal cpu_data_enable: std_ulogic;
    signal n_IRQ: std_ulogic;
    signal ppu_address: std_ulogic_vector(13 downto 0);
    signal n_PA13, n_RD: std_ulogic;
    signal ppu_data_out: std_ulogic_vector(7 downto 0);
    signal ppu_data_enable: std_ulogic;
    signal CIRAM_A10, CIRAM_n_CE: std_ulogic;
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
            cart_M2 => open,
            cart_read_not_write_R_NOT_W => open,
            cart_cpu_data => open,
            cart_cpu_data_in => cpu_data_out,
            cart_cpu_data_enable => cpu_data_enable,
            cart_n_IRQ => n_IRQ,
            cart_ppu_address => ppu_address,
            cart_n_PA13 => n_PA13,
            cart_n_RD => n_RD,
            cart_n_WR => open,
            cart_ppu_data => open,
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

    cartridge: nrom
        generic map(
            nrom_256 => nrom_256,
            horizontal_mirroring => horizontal_mirroring
        )
        port map(
            cpu_address => cpu_address,
            n_ROMSEL => n_ROMSEL,
            cpu_data_out => cpu_data_out,
            cpu_data_enable => cpu_data_enable,
            n_IRQ => n_IRQ,
            ppu_address => ppu_address,
            n_PA13 => n_PA13,
            n_RD => n_RD,
            ppu_data_out => ppu_data_out,
            ppu_data_enable => ppu_data_enable,
            CIRAM_A10 => CIRAM_A10,
            CIRAM_n_CE => CIRAM_n_CE,
            prg_rom_address => prg_rom_address,
            prg_rom_data => prg_rom_data,
            chr_rom_address => chr_rom_address,
            chr_rom_data => chr_rom_data
        );
end architecture rtl;
