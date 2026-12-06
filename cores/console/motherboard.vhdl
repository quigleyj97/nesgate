library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

--! @file
--! @brief The NES motherboard: the 2A03, the 2C02, their RAM, the address
--! decoder, and the cartridge and controller ports
--! @details This entity is the front-loading NES's main board, the chips
--! that sit between the @ref ricoh_2a03 "CPU", the @ref ricoh_2c02 "PPU",
--! and the connectors:
--!
--! - **Clock.** One oscillator drives both chips' `CLK` pins. The 2A03
--!   divides it by 12 and the 2C02 by 4, so a CPU cycle is three dots.
--! - **Reset.** The reset button (through the CIC, which isn't modeled)
--!   drives both chips' `/RES`. On the Famicom, the PPU's is tied high instead.
--! - **Address decoder.** A 74HC139 decodes `M2` and A13-A15 into the chip
--!   selects: the work RAM's `/CE` (`$0000`-`$1FFF`), the PPU's `/CS`
--!   (`$2000`-`$3FFF`), and the cartridge's `/ROMSEL` (`$8000`-`$FFFF`),
--!   each active only while `M2` is high. `$4000`-`$7FFF` selects nothing on
--!   the board: the 2A03 answers its own registers, and the cartridge sees
--!   the address on its connector.
--! - **Work RAM.** A 2 KiB SRAM on A0-A10, mirrored four times. Its `/WE` is
--!   R/W, and it drives the data bus while selected for a read.
--! - **Interrupts.** The PPU's `/INT` drives the CPU's `/NMI`, and the
--!   cartridge's `/IRQ` the CPU's `/IRQ`.
--! - **Controller ports.** `OUT0` is both ports' strobe, and `/IN0` and
--!   `/IN1` are port 1's and port 2's clocks. Two 74HC368 inverting buffers
--!   drive the data bus while `$4016` (`/IN0`) or `$4017` (`/IN1`) is read:
--!   D0, D3 and D4 from that port, and D1 and D2 from the expansion port,
--!   which isn't modeled, so its pulled-up lines read as zero. D5-D7 aren't
--!   driven, so they're open bus.
--! - **VRAM.** A 74LS373 latches the low byte of the PPU's address from
--!   AD0-AD7 while ALE is high, making PA0-PA7. A 2 KiB SRAM, the
--!   nametable RAM (CIRAM), is on PA0-PA9 and the AD pins. The cartridge
--!   picks its A10 (`CIRAM A10`) and `/CE` (`CIRAM /CE`), which sets the
--!   nametables' mirroring. Its `/OE` is the PPU's `/RD`, and its `/WE` the
--!   PPU's `/WR`.
--! - **Video and audio.** The PPU's video and the APU's channels are passed
--!   out as they are, since both DACs are analog (see @ref ricoh_2c02 and
--!   @ref ricoh_2a03).
--!
--! **Buses.** The CPU's data bus and the PPU's AD bus are wired-ANDs, as in
--! the chips (see @ref ricoh_2a03): each driver is all ones when released,
--! and the bus is their AND. A bit nothing drives keeps what the bus last
--! held, like the traces' charge. That's the NES's open bus, modeled by a
--! keeper latch sampled every @ref metaclock. A read of `$5000`, which
--! nothing answers, gives `$50`, the last byte the CPU fetched.
--!
--! Each chip has a path from its data input to its data output, gated by
--! R/W in opposite senses (it drives its pins only while R/W says it's the
--! one talking, and takes them in only while it isn't), so neither path
--! ever conducts. But the gates are muxes, and synthesis sees the two
--! chips' paths and the bus between them as a combinational loop, which a
--! register has to break. So the 2A03's data input is the bus as everything
--! *else* drives it, and the 2C02's is the keeper: the bus a metaclock late.
--!
--! The 2C02 only takes its pins in while the CPU writes to it, and its
--! registers keep the last byte the write puts on them, so the delay
--! doesn't change what they end up holding. What it changes is the start of
--! a CPU write: `M2`, and so `/CS`, rises three `CLK` half-cycles before the
--! CPU's Phi2, and until Phi2 the 2A03 drives the byte its bus last held,
--! usually the store's operand's high byte (`$20` for a PPU register). The
--! 2C02's latches see that byte for one metaclock longer, which at one
--! metaclock per half-cycle is four metaclocks of it rather than three, and
--! eleven of the written byte rather than twelve. The sprite DMA drives its
--! byte for the whole write, so its writes are unaffected. Breaking the loop on the 2A03's side
--! instead would delay every read of the PPU's registers, which the
--! `$PPUSTATUS` race depends on.
--!
--! **Floating pins.** The 2A03 floats its address, R/W, `OUT` and `/IN` pins,
--! and `M2`, during reset (see @ref ricoh_2a03). The board keeps what they
--! last held, like the traces do, with one keeper latch per pin, so the
--! decoder and the RAM keep seeing the last address.
--!
--! **Memory timing.** The real SRAMs answer within their access time, some
--! time after their address settles. Here, each reads on the
--! @ref metaclock, one cycle after its address changes, as an FPGA's block
--! RAM does: at most a `CLK` half-cycle, well within any SRAM's access
--! time. Each stores while selected for a write, on every metaclock edge,
--! so the value on the bus as the write ends is the one that sticks. The
--! 74LS373 is sampled on the metaclock while ALE is high, like the chips'
--! latches. Both chips' addresses settle long before they read the data, so
--! the delays don't show.
entity motherboard is
    port(
        --! @ref metaclock: at least one cycle per half of `CLK`
        metaclock: in std_ulogic;
        --! The master clock, the oscillator both chips' `CLK` pins share
        clock_CLK: in std_ulogic;
        --! The reset button (through the CIC): low to hold both chips in reset
        reset_button_n: in std_ulogic;

        -- #region Controller ports
        --! `OUT0`-`OUT2`, as the board holds them. `OUT0` is both controller
        --! ports' strobe, and all three go to the expansion port.
        out_pins_OUT: out std_ulogic_vector(2 downto 0);
        --! Controller port 1's clock: `/IN0`, low while `$4016` is read
        controller_1_clock: out std_ulogic;
        --! Controller port 2's clock: `/IN1`, low while `$4017` is read
        controller_2_clock: out std_ulogic;
        --! Controller port 1's data lines, as the controller drives them, by
        --! the data bit they're buffered onto: D0, D3 and D4 (bits 0, 3 and
        --! 4). The buffer inverts them. Bits 1 and 2 aren't on the port, and
        --! are ignored. A port with nothing plugged in reads high.
        controller_1_data: in std_ulogic_vector(4 downto 0);
        --! Controller port 2's data lines, as for port 1
        controller_2_data: in std_ulogic_vector(4 downto 0);
        -- #endregion

        -- #region Cartridge connector, CPU side
        --! CPU A0-A14. A15 isn't on the connector.
        cart_cpu_address: out std_ulogic_vector(14 downto 0);
        --! `/ROMSEL`: low while `M2` is high and A15 is set
        cart_n_ROMSEL: out std_ulogic;
        --! `M2`, the CPU's clock for the cartridge
        cart_M2: out std_ulogic;
        --! The CPU's R/W
        cart_read_not_write_R_NOT_W: out std_ulogic;
        --! The CPU's data bus, as the board resolves it
        cart_cpu_data: out std_ulogic_vector(7 downto 0);
        --! The CPU's data bus, as the cartridge drives it: all ones when
        --! released
        cart_cpu_data_in: in std_ulogic_vector(7 downto 0);
        --! High while the cartridge drives `cart_cpu_data_in`
        cart_cpu_data_enable: in std_ulogic;
        --! `/IRQ`, open drain: low to interrupt the CPU, one when released
        cart_n_IRQ: in std_ulogic;
        -- #endregion

        -- #region Cartridge connector, PPU side
        --! PA0-PA13: the latched low byte and the PPU's A8-A13
        cart_ppu_address: out std_ulogic_vector(13 downto 0);
        --! `/PA13`, PA13 inverted, for the cartridge to select CIRAM with
        cart_n_PA13: out std_ulogic;
        --! The PPU's `/RD`
        cart_n_RD: out std_ulogic;
        --! The PPU's `/WR`
        cart_n_WR: out std_ulogic;
        --! The PPU's AD0-AD7 bus, as the board resolves it
        cart_ppu_data: out std_ulogic_vector(7 downto 0);
        --! The AD bus, as the cartridge drives it: all ones when released
        cart_ppu_data_in: in std_ulogic_vector(7 downto 0);
        --! High while the cartridge drives `cart_ppu_data_in`
        cart_ppu_data_enable: in std_ulogic;
        --! `CIRAM A10`: picks the nametable RAM's 1 KiB half
        cart_CIRAM_A10: in std_ulogic;
        --! `CIRAM /CE`: low to select the nametable RAM
        cart_CIRAM_n_CE: in std_ulogic;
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
end entity motherboard;

architecture rtl of motherboard is
    -- #region Components
    component ricoh_2a03 is
        port(
            metaclock: in std_ulogic;
            clock_CLK: in std_ulogic;
            reset_pin_n_RES: in std_ulogic;
            irq_pin_n_IRQ: in std_ulogic;
            nmi_pin_n_NMI: in std_ulogic;
            debug_pin_DBG: in std_ulogic;
            clock_M2: out std_ulogic;
            output_enable_M2: out std_ulogic;
            address: out std_ulogic_vector(15 downto 0);
            data_in: in std_ulogic_vector(7 downto 0);
            data_out: out std_ulogic_vector(7 downto 0);
            output_enable_data: out std_ulogic;
            read_not_write_R_NOT_W: out std_ulogic;
            sync_SYNC: out std_ulogic;
            out_pins_OUT: out std_ulogic_vector(2 downto 0);
            in0_pin_n_IN0: out std_ulogic;
            in1_pin_n_IN1: out std_ulogic;
            output_enable_pins: out std_ulogic;
            output_SQA: out std_ulogic_vector(3 downto 0);
            output_SQB: out std_ulogic_vector(3 downto 0);
            output_TRI: out std_ulogic_vector(3 downto 0);
            output_RND: out std_ulogic_vector(3 downto 0);
            output_DMC: out std_ulogic_vector(6 downto 0)
        );
    end component;
    component ricoh_2c02 is
        port(
            metaclock: in std_ulogic;
            clock_CLK: in std_ulogic;
            reset_pin_n_RES: in std_ulogic;
            read_not_write_R_NOT_W: in std_ulogic;
            register_select_RS: in std_ulogic_vector(2 downto 0);
            chip_select_pin_n_CS: in std_ulogic;
            data_in: in std_ulogic_vector(7 downto 0);
            data_out: out std_ulogic_vector(7 downto 0);
            interrupt_pin_n_INT: out std_ulogic;
            address_latch_enable_ALE: out std_ulogic;
            address_data_in: in std_ulogic_vector(7 downto 0);
            address_data_out: out std_ulogic_vector(7 downto 0);
            address_high: out std_ulogic_vector(5 downto 0);
            read_pin_n_RD: out std_ulogic;
            write_pin_n_WR: out std_ulogic;
            ext_in: in std_ulogic_vector(3 downto 0);
            ext_out: out std_ulogic_vector(3 downto 0);
            dac_level_L: out std_ulogic_vector(9 downto 0);
            tint_TINT: out std_ulogic;
            pixel_color: out std_ulogic_vector(5 downto 0);
            pixel_POUT: out std_ulogic
        );
    end component;
    for cpu: ricoh_2a03 use entity work.ricoh_2a03;
    for ppu: ricoh_2c02 use entity work.ricoh_2c02;
    -- #endregion

    constant RELEASED: std_ulogic_vector(7 downto 0) := (others => '1');

    -- #region 2A03 pins
    signal cpu_M2, cpu_enable_M2: std_ulogic;
    signal cpu_address: std_ulogic_vector(15 downto 0);
    signal cpu_data_out: std_ulogic_vector(7 downto 0);
    signal cpu_enable_data, cpu_enable_pins: std_ulogic;
    signal cpu_read_not_write: std_ulogic;
    signal cpu_out: std_ulogic_vector(2 downto 0);
    signal cpu_n_IN0, cpu_n_IN1: std_ulogic;
    signal n_NMI: std_ulogic;
    -- #endregion

    -- #region The pins the 2A03 floats, as the board holds them
    signal held_address: std_ulogic_vector(15 downto 0) := (others => '0');
    signal held_read_not_write: std_ulogic := '1';
    signal held_out: std_ulogic_vector(2 downto 0) := (others => '0');
    signal held_n_IN0, held_n_IN1: std_ulogic := '1';
    signal held_M2: std_ulogic := '0';
    --! The address pins, as the decoder, RAM and cartridge see them
    signal board_address: std_ulogic_vector(15 downto 0);
    --! The R/W pin, as the board sees it
    signal board_R_NOT_W: std_ulogic;
    --! The `OUT0`-`OUT2` pins, as the board sees them
    signal board_out: std_ulogic_vector(2 downto 0);
    --! The `/IN0` and `/IN1` pins, as the board sees them
    signal board_n_IN0, board_n_IN1: std_ulogic;
    --! `M2`, as the board sees it
    signal board_M2: std_ulogic;
    -- #endregion

    -- #region 74HC139 decoder outputs
    signal n_ROMSEL: std_ulogic;
    signal wram_n_CE: std_ulogic;
    signal ppu_n_CS: std_ulogic;
    -- #endregion

    -- #region CPU data bus
    type ram_type is array(0 to 2047) of std_ulogic_vector(7 downto 0);
    signal wram: ram_type := (others => (others => '0'));
    --! The work RAM's output, read every metaclock
    signal wram_data: std_ulogic_vector(7 downto 0) := (others => '0');
    signal ppu_data_out: std_ulogic_vector(7 downto 0);
    --! Each driver of the CPU's data bus, all ones when released
    signal cpu_DB, wram_DB, ppu_DB, cart_DB, joypad_DB: std_ulogic_vector(7 downto 0);
    --! Each driver's enable, by bit
    signal cpu_drives_DB, wram_drives_DB, ppu_drives_DB, cart_drives_DB, joypad_drives_DB: std_ulogic_vector(7 downto 0);
    --! The CPU's data bus, as everything drives it
    signal bus_DB: std_ulogic_vector(7 downto 0);
    --! The bus as everything but the 2A03 drives it, for the 2A03's data pins
    signal bus_DB_for_cpu: std_ulogic_vector(7 downto 0);
    --! What the bus last held, for the bits nothing drives (open bus)
    signal keeper_DB: std_ulogic_vector(7 downto 0) := (others => '1');
    --! The bits the 74HC368s drive while `$4016` or `$4017` is read
    signal joypad_lines: std_ulogic_vector(4 downto 0);
    -- #endregion

    -- #region PPU AD bus and VRAM
    signal ppu_ALE: std_ulogic;
    signal ppu_AD_out: std_ulogic_vector(7 downto 0);
    signal ppu_address_high: std_ulogic_vector(5 downto 0);
    signal ppu_n_RD, ppu_n_WR: std_ulogic;
    --! The 74LS373's outputs: PA0-PA7
    signal address_latch: std_ulogic_vector(7 downto 0) := (others => '0');
    --! PA0-PA13
    signal ppu_address: std_ulogic_vector(13 downto 0);
    signal ciram: ram_type := (others => (others => '0'));
    signal ciram_address: std_ulogic_vector(10 downto 0);
    --! The nametable RAM's output, read every metaclock
    signal ciram_data: std_ulogic_vector(7 downto 0) := (others => '0');
    --! Each driver of the AD bus, all ones when released
    signal ppu_AD, ciram_AD, cart_AD: std_ulogic_vector(7 downto 0);
    --! High while anything drives the AD bus
    signal driven_AD: std_ulogic;
    --! The AD bus, as everything drives it
    signal bus_AD: std_ulogic_vector(7 downto 0);
    --! What the AD bus last held, for when nothing drives it
    signal keeper_AD: std_ulogic_vector(7 downto 0) := (others => '1');
    -- #endregion
begin
    cpu: ricoh_2a03
        port map(
            metaclock => metaclock,
            clock_CLK => clock_CLK,
            reset_pin_n_RES => reset_button_n,
            irq_pin_n_IRQ => cart_n_IRQ,
            nmi_pin_n_NMI => n_NMI,
            -- Grounded on retail boards
            debug_pin_DBG => '0',
            clock_M2 => cpu_M2,
            output_enable_M2 => cpu_enable_M2,
            address => cpu_address,
            data_in => bus_DB_for_cpu,
            data_out => cpu_data_out,
            output_enable_data => cpu_enable_data,
            read_not_write_R_NOT_W => cpu_read_not_write,
            sync_SYNC => open,
            out_pins_OUT => cpu_out,
            in0_pin_n_IN0 => cpu_n_IN0,
            in1_pin_n_IN1 => cpu_n_IN1,
            output_enable_pins => cpu_enable_pins,
            output_SQA => output_SQA,
            output_SQB => output_SQB,
            output_TRI => output_TRI,
            output_RND => output_RND,
            output_DMC => output_DMC
        );

    ppu: ricoh_2c02
        port map(
            metaclock => metaclock,
            clock_CLK => clock_CLK,
            reset_pin_n_RES => reset_button_n,
            read_not_write_R_NOT_W => board_R_NOT_W,
            register_select_RS => board_address(2 downto 0),
            chip_select_pin_n_CS => ppu_n_CS,
            data_in => keeper_DB,
            data_out => ppu_data_out,
            interrupt_pin_n_INT => n_NMI,
            address_latch_enable_ALE => ppu_ALE,
            address_data_in => bus_AD,
            address_data_out => ppu_AD_out,
            address_high => ppu_address_high,
            read_pin_n_RD => ppu_n_RD,
            write_pin_n_WR => ppu_n_WR,
            -- Grounded on the NES: the PPU is the master, and its backdrop
            -- colour comes from the palette
            ext_in => "0000",
            ext_out => open,
            dac_level_L => dac_level_L,
            tint_TINT => tint_TINT,
            pixel_color => pixel_color,
            pixel_POUT => pixel_POUT
        );

    -- #region Floating pins
    board_address <= cpu_address when cpu_enable_pins = '1' else held_address;
    board_R_NOT_W <= cpu_read_not_write when cpu_enable_pins = '1' else held_read_not_write;
    board_out <= cpu_out when cpu_enable_pins = '1' else held_out;
    board_n_IN0 <= cpu_n_IN0 when cpu_enable_pins = '1' else held_n_IN0;
    board_n_IN1 <= cpu_n_IN1 when cpu_enable_pins = '1' else held_n_IN1;
    board_M2 <= cpu_M2 when cpu_enable_M2 = '1' else held_M2;

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            held_address <= board_address;
            held_read_not_write <= board_R_NOT_W;
            held_out <= board_out;
            held_n_IN0 <= board_n_IN0;
            held_n_IN1 <= board_n_IN1;
            held_M2 <= board_M2;
        end if;
    end process;
    -- #endregion

    -- #region 74HC139: M2 and A13-A15 to chip selects
    n_ROMSEL <= not (board_M2 and board_address(15));
    wram_n_CE <= '0' when board_M2 = '1' and board_address(15 downto 13) = "000" else '1';
    ppu_n_CS <= '0' when board_M2 = '1' and board_address(15 downto 13) = "001" else '1';
    -- #endregion

    -- #region CPU data bus
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if wram_n_CE = '0' and board_R_NOT_W = '0' then
                wram(to_integer(unsigned(board_address(10 downto 0)))) <= bus_DB;
            end if;
            wram_data <= wram(to_integer(unsigned(board_address(10 downto 0))));
        end if;
    end process;

    -- The 74HC368s invert the ports' lines. D1 and D2 come from the
    -- expansion port, whose lines are pulled up.
    joypad_lines <= not (controller_1_data(4 downto 3) & "11" & controller_1_data(0)) when board_n_IN0 = '0'
        else not (controller_2_data(4 downto 3) & "11" & controller_2_data(0)) when board_n_IN1 = '0'
        else (others => '1');

    cpu_drives_DB <= (others => cpu_enable_data);
    wram_drives_DB <= (others => not wram_n_CE and board_R_NOT_W);
    ppu_drives_DB <= (others => not ppu_n_CS and board_R_NOT_W);
    cart_drives_DB <= (others => cart_cpu_data_enable);
    joypad_drives_DB <= "000" & (4 downto 0 => not (board_n_IN0 and board_n_IN1));

    cpu_DB <= cpu_data_out when cpu_enable_data = '1' else RELEASED;
    wram_DB <= wram_data when wram_drives_DB(0) = '1' else RELEASED;
    ppu_DB <= ppu_data_out when ppu_drives_DB(0) = '1' else RELEASED;
    cart_DB <= cart_cpu_data_in when cart_cpu_data_enable = '1' else RELEASED;
    joypad_DB <= "111" & joypad_lines;

    bus_DB <= cpu_DB and wram_DB and ppu_DB and cart_DB and joypad_DB
        and (keeper_DB or cpu_drives_DB or wram_drives_DB or ppu_drives_DB or cart_drives_DB or joypad_drives_DB);
    bus_DB_for_cpu <= wram_DB and ppu_DB and cart_DB and joypad_DB
        and (keeper_DB or wram_drives_DB or ppu_drives_DB or cart_drives_DB or joypad_drives_DB);

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            keeper_DB <= bus_DB;
        end if;
    end process;
    -- #endregion

    -- #region PPU AD bus and VRAM
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            -- The 74LS373
            if ppu_ALE = '1' then
                address_latch <= bus_AD;
            end if;
            if cart_CIRAM_n_CE = '0' and ppu_n_WR = '0' then
                ciram(to_integer(unsigned(ciram_address))) <= bus_AD;
            end if;
            ciram_data <= ciram(to_integer(unsigned(ciram_address)));
            keeper_AD <= bus_AD;
        end if;
    end process;
    ppu_address <= ppu_address_high & address_latch;
    ciram_address <= cart_CIRAM_A10 & ppu_address(9 downto 0);

    -- The PPU drives AD0-AD7 unless it's reading
    ppu_AD <= ppu_AD_out;
    ciram_AD <= ciram_data when cart_CIRAM_n_CE = '0' and ppu_n_RD = '0' else RELEASED;
    cart_AD <= cart_ppu_data_in when cart_ppu_data_enable = '1' else RELEASED;
    driven_AD <= ppu_n_RD or (not cart_CIRAM_n_CE and not ppu_n_RD) or cart_ppu_data_enable;
    bus_AD <= ppu_AD and ciram_AD and cart_AD and (keeper_AD or (7 downto 0 => driven_AD));
    -- #endregion

    -- #region Connectors
    out_pins_OUT <= board_out;
    controller_1_clock <= board_n_IN0;
    controller_2_clock <= board_n_IN1;

    cart_cpu_address <= board_address(14 downto 0);
    cart_n_ROMSEL <= n_ROMSEL;
    cart_M2 <= board_M2;
    cart_read_not_write_R_NOT_W <= board_R_NOT_W;
    cart_cpu_data <= bus_DB;

    cart_ppu_address <= ppu_address;
    cart_n_PA13 <= not ppu_address(13);
    cart_n_RD <= ppu_n_RD;
    cart_n_WR <= ppu_n_WR;
    cart_ppu_data <= bus_AD;
    -- #endregion
end architecture rtl;
