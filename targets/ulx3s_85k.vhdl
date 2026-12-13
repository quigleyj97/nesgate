--! @file ulx3s_85k.vhdl
--! @brief Synthesis top level for the ULX3S (ECP5-85k): the whole NES, with
--! HDMI video and audio, and a USB gamepad
--! @details Runs the @ref console with a cartridge whose ROMs are in block
--! RAM, and shows its picture as 640x480 HDMI on the GPDI port, with
--! its sound. A USB gamepad on US2 is controller 1, along with the buttons.
--!
--! **Cartridge.** The ROMs come from the `cartridge_rom` package, which
--! `synth` generates from an iNES file (`util/ines_to_vhdl.py`, the
--! `NES_ROM` variable, `util/nestest.nes` by default). It also sets the
--! console's generics: the mapper (NROM or the MMC1) and its board's options.
--! A ROM ignores the address bits above its size. Each answers its address
--! two @ref metaclock cycles after it changes: one to read the block RAMs,
--! and one to pick between them, since a big ROM takes over a hundred, and
--! doing both in one cycle misses timing.
--!
--! **Clocks.** Two PLLs make three clocks from the 25 MHz oscillator:
--!
--! | Clock | Frequency | For |
--! |---|---|---|
--! | @ref metaclock | 42.857 MHz | The console. `CLK` toggles every metaclock, so it's 21.43 MHz, 0.23% under the NTSC NES's 21.477 MHz. |
--! | Pixel clock | 25 MHz | The HDMI controller, and reading the frame buffer |
--! | Shift clock | 125 MHz | The TMDS serializer |
--!
--! Both PLLs take their dividers and their loop filter settings
--! (`ICP_CURRENT`, `LPF_RESISTOR`, `MFG_ENABLE_FILTEROPAMP` and
--! `MFG_GMCREF_SEL`, as attributes) from `ecppll`.
--!
--! CEA-861 asks for a 25.175 MHz pixel clock, so the display refreshes at
--! 59.5 Hz, which displays accept. The NES runs at 60.1 frames a second
--! regardless, and the frame buffer sits between the two, so now and then a
--! frame is shown twice or not at all, and the picture can tear.
--!
--! **Video.** The @ref frame_capture writes the 2C02's picture into a
--! 256x240 frame buffer (block RAM, 6 bits a pixel), on the metaclock. The
--! @ref hdmi_controller reads it on the pixel clock, doubling each pixel
--! both ways (512x480), with a 64 pixel black border on each side, and the
--! @ref ntsc_palette turns each colour into RGB. Emphasis isn't shown (see
--! @ref frame_capture). Each TMDS lane goes through an `ODDRX1F` DDR
--! output register, two bits per shift clock. The GPDI pins are
--! `LVCMOS33D` in `ulx3s.lpf`, so each `gpdi_dp` pin drives its `gpdi_dn`
--! partner with the complement.
--!
--! **Audio.** The @ref audio_mixer mixes the APU's channels and filters them
--! as the NES's audio output does, on the metaclock, and the
--! @ref hdmi_controller samples the result at 48 kHz, averaging it over each
--! sample, and sends it as stereo L-PCM with both channels the same. The
--! pixel clock is exactly 25 MHz, so CTS is exactly 25000 for N = 6144.
--!
--! **Buttons.** The buttons are controller 1, a @ref standard_controller.
--! POWER is the console's reset button instead, which leaves six for the
--! pad's eight, so Select and Start are only on the USB gamepad:
--!
--! | Button | NES |
--! |---|---|
--! | FIRE1 | A |
--! | FIRE2 | B |
--! | POWER | The reset button |
--! | UP, DOWN, LEFT, RIGHT | The D-pad |
--!
--! **USB gamepad.** A low-speed USB gamepad on US2 (through an OTG adapter)
--! is controller 1 too: a button pressed on either is pressed. The
--! @ref usb_host runs on the metaclock, and the @ref gamepad_report reads
--! its reports with the DragonRise SNES-style gamepad's layout (`0079:0011`;
--! another gamepad needs its own generics), giving its D-pad, A, B, Select
--! and Start. US2's D+ and D- go to the FPGA through 27 Ω resistors, each on
--! two pins: `usb_fpga_bd_dp`/`usb_fpga_bd_dn`, single-ended and
--! bidirectional (a `BB` buffer each, which drives the pin while `T` is
--! low), and a differential input pair this doesn't use. Each line also has
--! a pin, `usb_fpga_pu_dp`/`usb_fpga_pu_dn`, that pulls it up when high (1.1
--! kΩ and a diode, for a device) or down when low (15 kΩ and a diode, for a
--! host), so this drives both low. The board powers US2's VBUS.
--!
--! Nothing is plugged into controller port 2.
--!
--! **Reset.** The console is held in reset until both PLLs lock and while
--! POWER is pressed, and for 2^16 metaclocks (1.5 ms) after, which also
--! keeps the button's bounces from giving the chips resets too short for
--! them. POWER doesn't reset the USB host, so the gamepad stays connected.
--!
--! **LEDs.** LED 0 lights while the console runs (out of reset), LED 1 once
--! the frame capture has found the 2C02's vertical sync, LEDs 2 and 3 while
--! the console's and the video's PLL are locked, and LEDs 4-7 show the D-pad
--! as the controller sees it, from the buttons or the USB gamepad.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

use work.cartridge_rom.all;

entity toplevel is
    port (
        clk_25mhz: in std_ulogic;
        led: out std_ulogic_vector(7 downto 0);
        --! POWER (active low), FIRE1, FIRE2, UP, DOWN, LEFT and RIGHT (active
        --! high)
        btn: in std_ulogic_vector(6 downto 0);
        --! The GPDI lanes' positive pins: TMDS channels 0-2 (blue, green,
        --! red), then the TMDS clock
        gpdi_dp: out std_ulogic_vector(3 downto 0);
        --! US2's D+ and D-
        usb_fpga_bd_dp: inout std_ulogic;
        usb_fpga_bd_dn: inout std_ulogic;
        --! US2's pull-ups (high) and pull-downs (low)
        usb_fpga_pu_dp: out std_ulogic;
        usb_fpga_pu_dn: out std_ulogic
    );
end entity;

architecture rtl of toplevel is
    -- #region Components
    component console is
        generic(
            mapper: natural range 0 to 1;
            nrom_256: boolean;
            horizontal_mirroring: boolean;
            prg_ram_size: natural;
            chr_ram: boolean;
            prg_rom_512k: boolean;
            prg_unbanked: boolean
        );
        port(
            metaclock: in std_ulogic;
            clock_CLK: in std_ulogic;
            reset_button_n: in std_ulogic;
            out_pins_OUT: out std_ulogic_vector(2 downto 0);
            controller_1_clock: out std_ulogic;
            controller_2_clock: out std_ulogic;
            controller_1_data: in std_ulogic_vector(4 downto 0);
            controller_2_data: in std_ulogic_vector(4 downto 0);
            prg_rom_address: out std_ulogic_vector(18 downto 0);
            prg_rom_data: in std_ulogic_vector(7 downto 0);
            chr_rom_address: out std_ulogic_vector(16 downto 0);
            chr_rom_data: in std_ulogic_vector(7 downto 0);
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
    component standard_controller is
        port(
            metaclock: in std_ulogic;
            buttons: in std_ulogic_vector(7 downto 0);
            strobe: in std_ulogic;
            clock: in std_ulogic;
            controller_data: out std_ulogic_vector(4 downto 0)
        );
    end component;
    component frame_capture is
        port(
            metaclock: in std_ulogic;
            sync_level: in std_ulogic;
            pixel_color: in std_ulogic_vector(5 downto 0);
            write_enable: out std_ulogic;
            write_address: out std_ulogic_vector(15 downto 0);
            write_data: out std_ulogic_vector(5 downto 0);
            locked: out std_ulogic
        );
    end component;
    component ntsc_palette is
        port(
            color: in std_ulogic_vector(5 downto 0);
            rgb: out std_ulogic_vector(23 downto 0)
        );
    end component;
    component audio_mixer is
        port(
            metaclock: in std_ulogic;
            clock_CLK: in std_ulogic;
            output_SQA: in std_ulogic_vector(3 downto 0);
            output_SQB: in std_ulogic_vector(3 downto 0);
            output_TRI: in std_ulogic_vector(3 downto 0);
            output_RND: in std_ulogic_vector(3 downto 0);
            output_DMC: in std_ulogic_vector(6 downto 0);
            audio_level: out std_ulogic_vector(15 downto 0)
        );
    end component;
    component hdmi_controller is
        generic (
            h_active: positive;
            h_front_porch: natural;
            h_sync: positive;
            h_back_porch: natural;
            v_active: positive;
            v_front_porch: natural;
            v_sync: positive;
            v_back_porch: natural;
            positive_sync: boolean;
            pixel_clock_frequency: positive;
            audio_sample_rate: positive;
            audio_clock_n: positive;
            video_id_code: natural range 0 to 127;
            wide_aspect: boolean
        );
        port (
            pixel_clock: in std_ulogic;
            shift_clock: in std_ulogic;
            video_data: in std_ulogic_vector(23 downto 0);
            x: out natural range 0 to h_active + h_front_porch + h_sync + h_back_porch - 1;
            y: out natural range 0 to v_active + v_front_porch + v_sync + v_back_porch - 1;
            audio_clock: in std_ulogic;
            audio_left: in std_ulogic_vector(15 downto 0);
            audio_right: in std_ulogic_vector(15 downto 0);
            lane_bits: out std_ulogic_vector(7 downto 0)
        );
    end component;
    component usb_host is
        generic (
            clock_frequency: positive
        );
        port (
            clock: in std_ulogic;
            reset: in std_ulogic;
            dp_in: in std_ulogic;
            dn_in: in std_ulogic;
            dp_out: out std_ulogic;
            dn_out: out std_ulogic;
            output_enable: out std_ulogic;
            connected: out std_ulogic;
            report_data: out std_ulogic_vector(63 downto 0);
            report_length: out natural range 0 to 8;
            report_valid: out std_ulogic
        );
    end component;
    component gamepad_report is
        generic (
            x_byte: natural range 0 to 7;
            y_byte: natural range 0 to 7;
            a_byte: natural range 0 to 7;
            a_bit: natural range 0 to 7;
            b_byte: natural range 0 to 7;
            b_bit: natural range 0 to 7;
            select_byte: natural range 0 to 7;
            select_bit: natural range 0 to 7;
            start_byte: natural range 0 to 7;
            start_bit: natural range 0 to 7
        );
        port (
            clock: in std_ulogic;
            connected: in std_ulogic;
            report_data: in std_ulogic_vector(63 downto 0);
            report_length: in natural range 0 to 8;
            report_valid: in std_ulogic;
            buttons: out std_ulogic_vector(7 downto 0)
        );
    end component;
    for nes: console use entity work.console;
    for controller_1: standard_controller use entity work.standard_controller;
    for usb: usb_host use entity work.usb_host;
    for gamepad: gamepad_report use entity work.gamepad_report;
    for capture: frame_capture use entity work.frame_capture;
    for palette: ntsc_palette use entity work.ntsc_palette;
    for mixer: audio_mixer use entity work.audio_mixer;
    for video: hdmi_controller use entity work.hdmi_controller;

    --! The ECP5 PLL. A black box: yosys maps it to the primitive.
    component EHXPLLL is
        generic (
            PLLRST_ENA: string;
            INTFB_WAKE: string;
            STDBY_ENABLE: string;
            DPHASE_SOURCE: string;
            OUTDIVIDER_MUXA: string;
            OUTDIVIDER_MUXB: string;
            OUTDIVIDER_MUXC: string;
            OUTDIVIDER_MUXD: string;
            CLKI_DIV: integer;
            CLKOP_ENABLE: string;
            CLKOP_DIV: integer;
            CLKOP_CPHASE: integer;
            CLKOP_FPHASE: integer;
            CLKOS_ENABLE: string;
            CLKOS_DIV: integer;
            CLKOS_CPHASE: integer;
            CLKOS_FPHASE: integer;
            FEEDBK_PATH: string;
            CLKFB_DIV: integer
        );
        port (
            CLKI: in std_ulogic;
            CLKFB: in std_ulogic;
            RST: in std_ulogic;
            STDBY: in std_ulogic;
            PHASESEL0: in std_ulogic;
            PHASESEL1: in std_ulogic;
            PHASEDIR: in std_ulogic;
            PHASESTEP: in std_ulogic;
            PHASELOADREG: in std_ulogic;
            PLLWAKESYNC: in std_ulogic;
            ENCLKOP: in std_ulogic;
            CLKOP: out std_ulogic;
            CLKOS: out std_ulogic;
            LOCK: out std_ulogic
        );
    end component;

    -- The PLLs' charge pump current and loop filter, as `ecppll` sets them.
    -- nextpnr reads these from the instances' attributes (not generics), and
    -- leaves each one zero without its attribute, which can keep a PLL from
    -- locking.
    attribute ICP_CURRENT: string;
    attribute LPF_RESISTOR: string;
    attribute MFG_ENABLE_FILTEROPAMP: string;
    attribute MFG_GMCREF_SEL: string;
    attribute ICP_CURRENT of console_pll, video_pll: label is "12";
    attribute LPF_RESISTOR of console_pll, video_pll: label is "8";
    attribute MFG_ENABLE_FILTEROPAMP of console_pll, video_pll: label is "1";
    attribute MFG_GMCREF_SEL of console_pll, video_pll: label is "2";

    --! The ECP5 DDR output register: sends `D0` after the rising edge of
    --! `SCLK` and `D1` after the falling edge. A black box, like the PLL.
    component ODDRX1F is
        port (
            D0: in std_ulogic;
            D1: in std_ulogic;
            SCLK: in std_ulogic;
            RST: in std_ulogic;
            Q: out std_ulogic
        );
    end component;

    --! The ECP5 bidirectional I/O buffer: drives `B` with `I` while `T` is
    --! low, and puts the pin's level on `O`. A black box, like the PLL.
    component BB is
        port (
            I: in std_ulogic;
            T: in std_ulogic;
            O: out std_ulogic;
            B: inout std_ulogic
        );
    end component;
    -- #endregion

    -- #region Clocks and reset
    signal metaclock: std_ulogic;
    signal console_pll_locked: std_ulogic;
    signal shift_clock: std_ulogic;
    signal pixel_clock: std_ulogic;
    signal video_pll_locked: std_ulogic;

    --! The master clock, toggled every metaclock
    signal clock_CLK: std_ulogic := '0';
    --! Both PLLs' locks, synchronized to the metaclock
    signal locked_sync: std_ulogic_vector(1 downto 0) := (others => '0');
    --! Counts metaclocks once the PLLs lock and POWER is released, holding
    --! the console in reset until it's done
    signal reset_count: unsigned(15 downto 0) := (others => '0');
    signal reset_done: std_ulogic := '0';
    signal reset_button_n: std_ulogic := '0';
    -- #endregion

    -- #region Buttons
    --! The buttons, synchronized to the metaclock: two registers each
    signal buttons_meta: std_ulogic_vector(6 downto 0) := (0 => '1', others => '0');
    signal buttons_sync: std_ulogic_vector(6 downto 0) := (0 => '1', others => '0');
    --! Controller 1's buttons: A, B, Select, Start, Up, Down, Left, Right
    signal pad: std_ulogic_vector(7 downto 0);
    --! The board's buttons, in the same order
    signal board_pad: std_ulogic_vector(7 downto 0);
    signal out_pins: std_ulogic_vector(2 downto 0);
    signal controller_1_clock: std_ulogic;
    signal controller_1_data: std_ulogic_vector(4 downto 0);
    -- #endregion

    -- #region USB gamepad
    signal usb_reset: std_ulogic;
    signal usb_dp_in: std_ulogic;
    signal usb_dn_in: std_ulogic;
    signal usb_dp_out: std_ulogic;
    signal usb_dn_out: std_ulogic;
    signal usb_output_enable: std_ulogic;
    --! The buffers' `T`: high to let go of the pins
    signal usb_release: std_ulogic;
    signal usb_connected: std_ulogic;
    signal usb_report: std_ulogic_vector(63 downto 0);
    signal usb_report_length: natural range 0 to 8;
    signal usb_report_valid: std_ulogic;
    --! The gamepad's buttons, in controller 1's order
    signal usb_pad: std_ulogic_vector(7 downto 0);
    -- #endregion

    -- #region Cartridge
    signal prg_rom_address: std_ulogic_vector(18 downto 0);
    --! The PRG ROM's byte, a metaclock before the console gets it
    signal prg_rom_read: std_ulogic_vector(7 downto 0) := (others => '1');
    signal prg_rom_data: std_ulogic_vector(7 downto 0) := (others => '1');
    signal chr_rom_address: std_ulogic_vector(16 downto 0);
    --! The CHR ROM's byte, a metaclock before the console gets it
    signal chr_rom_read: std_ulogic_vector(7 downto 0) := (others => '1');
    signal chr_rom_data: std_ulogic_vector(7 downto 0) := (others => '1');
    -- #endregion

    -- #region Audio
    signal output_SQA: std_ulogic_vector(3 downto 0);
    signal output_SQB: std_ulogic_vector(3 downto 0);
    signal output_TRI: std_ulogic_vector(3 downto 0);
    signal output_RND: std_ulogic_vector(3 downto 0);
    signal output_DMC: std_ulogic_vector(6 downto 0);
    --! The mixed and filtered audio, on the metaclock
    signal audio_level: std_ulogic_vector(15 downto 0);
    -- #endregion

    -- #region Video
    constant H_ACTIVE: positive := 640;
    constant V_ACTIVE: positive := 480;
    constant H_TOTAL: positive := 800;
    constant V_TOTAL: positive := 525;
    --! The black border left and right of the doubled picture
    constant BORDER: natural := (H_ACTIVE - 2 * 256) / 2;

    signal dac_level: std_ulogic_vector(9 downto 0);
    signal pixel_color: std_ulogic_vector(5 downto 0);
    signal capture_write: std_ulogic;
    signal capture_address: std_ulogic_vector(15 downto 0);
    signal capture_data: std_ulogic_vector(5 downto 0);
    signal capture_locked: std_ulogic;

    --! The frame: the colour of line y, pixel x at y * 256 + x. Lines
    --! 240-255 are never written or shown. Starts black (`$0F`).
    type frame_buffer_t is array(0 to 65535) of std_ulogic_vector(5 downto 0);
    signal frame_buffer: frame_buffer_t := (others => "001111");

    signal x: natural range 0 to H_TOTAL - 1;
    signal y: natural range 0 to V_TOTAL - 1;
    --! The frame buffer address of the pixel after (x, y)
    signal read_address: unsigned(15 downto 0);
    --! The colour of the pixel at (x, y), read a pixel clock ago
    signal frame_color: std_ulogic_vector(5 downto 0) := (others => '0');
    signal rgb: std_ulogic_vector(23 downto 0);
    signal video_data: std_ulogic_vector(23 downto 0);
    signal lane_bits: std_ulogic_vector(7 downto 0);
    -- #endregion
begin
    -- #region Clocks and reset
    -- 25 MHz in, VCO at 600 MHz, CLKOP (the metaclock) at 42.857 MHz.
    -- Parameters from `ecppll -i 25 -o 42.954545`.
    console_pll: EHXPLLL
        generic map (
            PLLRST_ENA => "DISABLED",
            INTFB_WAKE => "DISABLED",
            STDBY_ENABLE => "DISABLED",
            DPHASE_SOURCE => "DISABLED",
            OUTDIVIDER_MUXA => "DIVA",
            OUTDIVIDER_MUXB => "DIVB",
            OUTDIVIDER_MUXC => "DIVC",
            OUTDIVIDER_MUXD => "DIVD",
            CLKI_DIV => 7,
            CLKOP_ENABLE => "ENABLED",
            CLKOP_DIV => 14,
            CLKOP_CPHASE => 7,
            CLKOP_FPHASE => 0,
            CLKOS_ENABLE => "DISABLED",
            CLKOS_DIV => 1,
            CLKOS_CPHASE => 0,
            CLKOS_FPHASE => 0,
            FEEDBK_PATH => "CLKOP",
            CLKFB_DIV => 12
        )
        port map (
            CLKI => clk_25mhz,
            CLKFB => metaclock,
            RST => '0',
            STDBY => '0',
            PHASESEL0 => '0',
            PHASESEL1 => '0',
            PHASEDIR => '1',
            PHASESTEP => '1',
            PHASELOADREG => '1',
            PLLWAKESYNC => '0',
            ENCLKOP => '0',
            CLKOP => metaclock,
            CLKOS => open,
            LOCK => console_pll_locked
        );

    -- 25 MHz in, VCO at 625 MHz, CLKOP (the shift clock) at 125 MHz and CLKOS
    -- (the pixel clock) at 25 MHz. Parameters from `ecppll -i 25 -o 125
    -- --clkout1 25`: equal CPHASEs line up the two clocks' rising edges.
    video_pll: EHXPLLL
        generic map (
            PLLRST_ENA => "DISABLED",
            INTFB_WAKE => "DISABLED",
            STDBY_ENABLE => "DISABLED",
            DPHASE_SOURCE => "DISABLED",
            OUTDIVIDER_MUXA => "DIVA",
            OUTDIVIDER_MUXB => "DIVB",
            OUTDIVIDER_MUXC => "DIVC",
            OUTDIVIDER_MUXD => "DIVD",
            CLKI_DIV => 1,
            CLKOP_ENABLE => "ENABLED",
            CLKOP_DIV => 5,
            CLKOP_CPHASE => 2,
            CLKOP_FPHASE => 0,
            CLKOS_ENABLE => "ENABLED",
            CLKOS_DIV => 25,
            CLKOS_CPHASE => 2,
            CLKOS_FPHASE => 0,
            FEEDBK_PATH => "CLKOP",
            CLKFB_DIV => 5
        )
        port map (
            CLKI => clk_25mhz,
            CLKFB => shift_clock,
            RST => '0',
            STDBY => '0',
            PHASESEL0 => '0',
            PHASESEL1 => '0',
            PHASEDIR => '1',
            PHASESTEP => '1',
            PHASELOADREG => '1',
            PLLWAKESYNC => '0',
            ENCLKOP => '0',
            CLKOP => shift_clock,
            CLKOS => pixel_clock,
            LOCK => video_pll_locked
        );

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            -- One metaclock per CLK half-cycle, the fastest the chips allow
            clock_CLK <= not clock_CLK;

            locked_sync <= (console_pll_locked and video_pll_locked) & locked_sync(1);
            if locked_sync(0) = '0' or buttons_sync(0) = '0' then
                reset_count <= (others => '0');
                reset_done <= '0';
            elsif reset_done = '0' then
                reset_count <= reset_count + 1;
                if reset_count = (reset_count'range => '1') then
                    reset_done <= '1';
                end if;
            end if;

            buttons_meta <= btn;
            buttons_sync <= buttons_meta;
            reset_button_n <= reset_done;
        end if;
    end process;
    -- #endregion

    -- #region Console
    nes: console
        generic map(
            mapper => MAPPER,
            nrom_256 => NROM_256,
            horizontal_mirroring => HORIZONTAL_MIRRORING,
            prg_ram_size => PRG_RAM_SIZE,
            chr_ram => CHR_RAM,
            prg_rom_512k => PRG_ROM_512K,
            prg_unbanked => PRG_UNBANKED
        )
        port map(
            metaclock => metaclock,
            clock_CLK => clock_CLK,
            reset_button_n => reset_button_n,
            out_pins_OUT => out_pins,
            controller_1_clock => controller_1_clock,
            controller_2_clock => open,
            controller_1_data => controller_1_data,
            -- Nothing plugged in: the lines read high
            controller_2_data => (others => '1'),
            prg_rom_address => prg_rom_address,
            prg_rom_data => prg_rom_data,
            chr_rom_address => chr_rom_address,
            chr_rom_data => chr_rom_data,
            dac_level_L => dac_level,
            tint_TINT => open,
            pixel_color => pixel_color,
            pixel_POUT => open,
            output_SQA => output_SQA,
            output_SQB => output_SQB,
            output_TRI => output_TRI,
            output_RND => output_RND,
            output_DMC => output_DMC
        );

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            prg_rom_read <= PRG_ROM(to_integer(unsigned(prg_rom_address)) mod PRG_ROM'length);
            chr_rom_read <= CHR_ROM(to_integer(unsigned(chr_rom_address)) mod CHR_ROM'length);
            prg_rom_data <= prg_rom_read;
            chr_rom_data <= chr_rom_read;
        end if;
    end process;

    board_pad <= (
        0 => buttons_sync(1),       -- A: FIRE1
        1 => buttons_sync(2),       -- B: FIRE2
        2 => '0',                   -- Select
        3 => '0',                   -- Start
        4 => buttons_sync(3),       -- Up
        5 => buttons_sync(4),       -- Down
        6 => buttons_sync(5),       -- Left
        7 => buttons_sync(6)        -- Right
    );
    pad <= board_pad or usb_pad;

    controller_1: standard_controller
        port map(
            metaclock => metaclock,
            buttons => pad,
            strobe => out_pins(0),
            clock => controller_1_clock,
            controller_data => controller_1_data
        );
    -- #endregion

    -- #region USB gamepad
    -- Not reset by POWER, so the gamepad stays connected
    usb_reset <= not locked_sync(0);

    usb: usb_host
        generic map (
            -- The metaclock, 42.857 MHz
            clock_frequency => 42_857_143
        )
        port map (
            clock => metaclock,
            reset => usb_reset,
            dp_in => usb_dp_in,
            dn_in => usb_dn_in,
            dp_out => usb_dp_out,
            dn_out => usb_dn_out,
            output_enable => usb_output_enable,
            connected => usb_connected,
            report_data => usb_report,
            report_length => usb_report_length,
            report_valid => usb_report_valid
        );

    usb_release <= not usb_output_enable;
    usb_dp_pin: BB port map (I => usb_dp_out, T => usb_release, O => usb_dp_in, B => usb_fpga_bd_dp);
    usb_dn_pin: BB port map (I => usb_dn_out, T => usb_release, O => usb_dn_in, B => usb_fpga_bd_dn);

    -- A host pulls both lines down
    usb_fpga_pu_dp <= '0';
    usb_fpga_pu_dn <= '0';

    -- The DragonRise SNES-style gamepad's layout (0079:0011)
    gamepad: gamepad_report
        generic map (
            x_byte => 3,
            y_byte => 4,
            a_byte => 5,
            a_bit => 5,
            b_byte => 5,
            b_bit => 6,
            select_byte => 6,
            select_bit => 4,
            start_byte => 6,
            start_bit => 5
        )
        port map (
            clock => metaclock,
            connected => usb_connected,
            report_data => usb_report,
            report_length => usb_report_length,
            report_valid => usb_report_valid,
            buttons => usb_pad
        );
    -- #endregion

    -- #region Frame buffer
    capture: frame_capture
        port map(
            metaclock => metaclock,
            sync_level => dac_level(0),
            pixel_color => pixel_color,
            write_enable => capture_write,
            write_address => capture_address,
            write_data => capture_data,
            locked => capture_locked
        );

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if capture_write = '1' then
                frame_buffer(to_integer(unsigned(capture_address))) <= capture_data;
            end if;
        end if;
    end process;

    -- The frame buffer takes a pixel clock to read, so read a pixel ahead.
    -- The first two pixels of a line are read with the last line's y, but
    -- they're in the border.
    process(x, y)
        variable doubled_x: natural range 0 to H_TOTAL;
        variable nes_x, nes_y: natural range 0 to 255;
    begin
        doubled_x := x + 1;
        if doubled_x >= BORDER and doubled_x < BORDER + 512 then
            nes_x := (doubled_x - BORDER) / 2;
        else
            nes_x := 0;
        end if;
        if y < V_ACTIVE then
            nes_y := y / 2;
        else
            nes_y := 0;
        end if;
        read_address <= to_unsigned(nes_y, 8) & to_unsigned(nes_x, 8);
    end process;

    process(pixel_clock)
    begin
        if rising_edge(pixel_clock) then
            frame_color <= frame_buffer(to_integer(read_address));
        end if;
    end process;
    -- #endregion

    -- #region Audio
    mixer: audio_mixer
        port map(
            metaclock => metaclock,
            clock_CLK => clock_CLK,
            output_SQA => output_SQA,
            output_SQB => output_SQB,
            output_TRI => output_TRI,
            output_RND => output_RND,
            output_DMC => output_DMC,
            audio_level => audio_level
        );
    -- #endregion

    -- #region Video
    palette: ntsc_palette port map(color => frame_color, rgb => rgb);

    video_data <= rgb when x >= BORDER and x < BORDER + 512 and y < V_ACTIVE else (others => '0');

    -- CEA-861 640x480p (VIC 1), with 48 kHz audio
    video: hdmi_controller
        generic map (
            h_active => H_ACTIVE,
            h_front_porch => 16,
            h_sync => 96,
            h_back_porch => 48,
            v_active => V_ACTIVE,
            v_front_porch => 10,
            v_sync => 2,
            v_back_porch => 33,
            positive_sync => false,
            pixel_clock_frequency => 25_000_000,
            audio_sample_rate => 48_000,
            audio_clock_n => 6144,
            video_id_code => 1,
            wide_aspect => false
        )
        port map (
            pixel_clock => pixel_clock,
            shift_clock => shift_clock,
            video_data => video_data,
            x => x,
            y => y,
            audio_clock => metaclock,
            -- The NES is mono
            audio_left => audio_level,
            audio_right => audio_level,
            lane_bits => lane_bits
        );

    blue_output: ODDRX1F port map (
        D0 => lane_bits(0), D1 => lane_bits(1), SCLK => shift_clock, RST => '0', Q => gpdi_dp(0)
    );
    green_output: ODDRX1F port map (
        D0 => lane_bits(2), D1 => lane_bits(3), SCLK => shift_clock, RST => '0', Q => gpdi_dp(1)
    );
    red_output: ODDRX1F port map (
        D0 => lane_bits(4), D1 => lane_bits(5), SCLK => shift_clock, RST => '0', Q => gpdi_dp(2)
    );
    clock_output: ODDRX1F port map (
        D0 => lane_bits(6), D1 => lane_bits(7), SCLK => shift_clock, RST => '0', Q => gpdi_dp(3)
    );
    -- #endregion

    led(0) <= reset_button_n;
    led(1) <= capture_locked;
    led(2) <= console_pll_locked;
    led(3) <= video_pll_locked;
    led(7 downto 4) <= pad(7 downto 4);
end architecture;
