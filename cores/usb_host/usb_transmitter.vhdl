--! @file usb_transmitter.vhdl
--! @brief Sends low-speed USB packets and keep-alives on D+ and D-
--! @details Sends one packet at a time, as section 7.1 of the USB 2.0
--! specification describes it, at low speed's 1.5 Mb/s:
--!
--! - **Packet.** The SYNC pattern (section 7.1.10: seven zeros and a one),
--!   then the PID byte (the PID and its complement, section 8.3.1), then the
--!   rest of the packet by the PID's type (section 8.4):
--!   - a token (`OUT`, `IN`, `SETUP`): `address`, `endpoint` and their CRC5;
--!   - data (`DATA0`, `DATA1`): `data_length` bytes and their CRC16;
--!   - a handshake (`ACK`, `NAK`, `STALL`): nothing more.
--!
--!   Every field goes out low bit first, except the CRCs, which are inverted
--!   and go out high bit first (section 8.3.5).
--! - **Bit stuffing** (section 7.1.9): a zero after every six ones in a row,
--!   counting from the one that ends SYNC, even if the next thing is the EOP.
--! - **NRZI** (section 7.1.8): a zero changes the line between J and K, a one
--!   leaves it.
--! - **EOP** (section 7.1.13.2): SE0 for two bits, J for one, then the
--!   transmitter lets go of the line (`output_enable` low).
--!
--! `send_keep_alive` sends an EOP on its own, which is low speed's keep-alive
--! (section 11.8.4.1).
--!
--! **Line states.** At low speed, J is D- high and D+ low, K is the
--! opposite, and SE0 is both low (section 7.1.7.1). The line idles in J.
--!
--! **Timing.** A phase accumulator counts out bit times from the clock, so
--! the clock doesn't have to be a multiple of 1.5 MHz: each bit lasts
--! `clock_frequency` / 1.5 MHz clocks, rounded down or up, and exactly that
--! on average. `bit_tick` pulses once every bit time, whether or not a packet
--! is going out, so the @ref usb_host can count bit times with it. A packet
--! starts on the first bit time after `send` or `send_keep_alive`, and
--! `done` pulses as the transmitter lets go of the line after it.
--!
--! **Data.** The transmitter reads the data packet's bytes as it needs them:
--! `data_index` says which, and `data_byte` must hold that byte by the end of
--! the byte before it (the PID, for byte 0).

library ieee;
use ieee.std_logic_1164.all;

use work.usb_definitions.all;

entity usb_transmitter is
    generic (
        --! The clock's frequency, in Hz: at least 4 times the bit rate. The
        --! default is the ULX3S target's metaclock.
        clock_frequency: positive := 42_857_143
    );
    port (
        clock: in std_ulogic;
        --! Sends a packet, made from `pid`, `address`, `endpoint` and
        --! `data_length` as they are now. Ignored while `busy`.
        send: in std_ulogic;
        --! Sends a keep-alive. Ignored while `busy`.
        send_keep_alive: in std_ulogic;
        --! The packet's PID, which decides its type
        pid: in std_ulogic_vector(3 downto 0);
        --! A token's address and endpoint
        address: in std_ulogic_vector(6 downto 0);
        endpoint: in std_ulogic_vector(3 downto 0);
        --! A data packet's length, in bytes
        data_length: in natural range 0 to 8;
        --! The data byte the transmitter will read next
        data_index: out natural range 0 to 7;
        --! The data byte at `data_index`
        data_byte: in std_ulogic_vector(7 downto 0);
        --! High from `send` or `send_keep_alive` until the line is let go
        busy: out std_ulogic;
        --! Pulses as the line is let go after a packet or keep-alive
        done: out std_ulogic;
        --! Pulses once every bit time
        bit_tick: out std_ulogic;
        dp_out: out std_ulogic;
        dn_out: out std_ulogic;
        --! High while the transmitter drives the line
        output_enable: out std_ulogic
    );
end entity usb_transmitter;

architecture rtl of usb_transmitter is
    --! What the next bit time sends
    type field_t is (
        IDLE,
        --! A packet or keep-alive waits for the next bit time
        STARTING,
        SYNC_FIELD,
        PID_FIELD,
        TOKEN_FIELD,
        CRC5_FIELD,
        DATA_FIELD,
        CRC16_FIELD,
        --! Every bit is out: a stuffed zero if one is due, then the EOP
        END_OF_DATA,
        EOP_SE0_FIRST,
        EOP_SE0_SECOND,
        EOP_J,
        RELEASE
    );

    --! Counts `LOW_SPEED_BIT_RATE` per clock, wrapping at `clock_frequency`
    --! once per bit time
    signal phase: natural range 0 to clock_frequency - 1 := 0;
    signal field: field_t := IDLE;

    -- #region The packet, latched from the ports
    --! High if the job is a keep-alive, not a packet
    signal keep_alive: std_ulogic := '0';
    signal packet_pid: std_ulogic_vector(3 downto 0) := (others => '0');
    --! The token's address, then its endpoint, as they're sent
    signal packet_token: std_ulogic_vector(10 downto 0) := (others => '0');
    signal packet_length: natural range 0 to 8 := 0;
    -- #endregion

    --! The field's bits still to send, the next in bit 0
    signal shift: std_ulogic_vector(15 downto 0) := (others => '0');
    signal bits_left: natural range 0 to 16 := 0;
    --! How many data bytes have been taken into `shift`
    signal bytes_taken: natural range 0 to 8 := 0;
    --! The ones sent in a row, counting stuffing's
    signal ones: natural range 0 to 6 := 0;
    --! The line state the last bit left: '1' for J, '0' for K
    signal level: std_ulogic := '1';
    signal crc5: std_ulogic_vector(4 downto 0) := (others => '1');
    signal crc16: std_ulogic_vector(15 downto 0) := (others => '1');

    signal drive: std_ulogic := '0';
    signal line_dp: std_ulogic := '0';
    signal line_dn: std_ulogic := '1';
    signal tick_pulse: std_ulogic := '0';
    signal done_pulse: std_ulogic := '0';
begin
    process(clock)
        variable tick: boolean;
        variable next_field: field_t;
        variable next_shift: std_ulogic_vector(15 downto 0);
        variable next_bits_left: natural range 0 to 16;
        variable next_bytes_taken: natural range 0 to 8;
        variable next_ones: natural range 0 to 6;
        variable next_level: std_ulogic;
        variable next_crc5: std_ulogic_vector(4 downto 0);
        variable next_crc16: std_ulogic_vector(15 downto 0);
        variable next_drive: std_ulogic;
        variable se0: boolean;
        variable data_bit: std_ulogic;
    begin
        if rising_edge(clock) then
            tick := phase >= clock_frequency - LOW_SPEED_BIT_RATE;
            if tick then
                phase <= phase + LOW_SPEED_BIT_RATE - clock_frequency;
                tick_pulse <= '1';
            else
                phase <= phase + LOW_SPEED_BIT_RATE;
                tick_pulse <= '0';
            end if;
            done_pulse <= '0';

            next_field := field;
            next_shift := shift;
            next_bits_left := bits_left;
            next_bytes_taken := bytes_taken;
            next_ones := ones;
            next_level := level;
            next_crc5 := crc5;
            next_crc16 := crc16;
            next_drive := drive;
            se0 := false;

            if field = IDLE then
                if send = '1' then
                    next_field := STARTING;
                    keep_alive <= '0';
                    packet_pid <= pid;
                    packet_token <= endpoint & address;
                    packet_length <= data_length;
                    next_bytes_taken := 0;
                elsif send_keep_alive = '1' then
                    next_field := STARTING;
                    keep_alive <= '1';
                end if;
            elsif tick then
                if field = STARTING then
                    next_drive := '1';
                    if keep_alive = '1' then
                        next_field := EOP_SE0_FIRST;
                    else
                        -- SYNC: seven zeros, then a one, from an idle J
                        next_field := SYNC_FIELD;
                        next_shift := x"0080";
                        next_bits_left := 8;
                        next_ones := 0;
                        next_level := '1';
                        next_crc5 := (others => '1');
                        next_crc16 := (others => '1');
                    end if;
                end if;

                case next_field is
                    when SYNC_FIELD | PID_FIELD | TOKEN_FIELD | CRC5_FIELD | DATA_FIELD | CRC16_FIELD
                        | END_OF_DATA =>
                        if next_ones = 6 then
                            -- A stuffed zero
                            next_ones := 0;
                            next_level := not next_level;
                        elsif next_field = END_OF_DATA then
                            se0 := true;
                            next_field := EOP_SE0_SECOND;
                        else
                            data_bit := next_shift(0);
                            next_shift := '0' & next_shift(15 downto 1);
                            next_bits_left := next_bits_left - 1;
                            if data_bit = '1' then
                                next_ones := next_ones + 1;
                            else
                                next_ones := 0;
                                next_level := not next_level;
                            end if;
                            if next_field = TOKEN_FIELD then
                                next_crc5 := crc_step(next_crc5, data_bit, CRC5_POLYNOMIAL);
                            elsif next_field = DATA_FIELD then
                                next_crc16 := crc_step(next_crc16, data_bit, CRC16_POLYNOMIAL);
                            end if;

                            if next_bits_left = 0 then
                                case next_field is
                                    when SYNC_FIELD =>
                                        next_field := PID_FIELD;
                                        next_shift := x"00" & (not packet_pid) & packet_pid;
                                        next_bits_left := 8;
                                    when PID_FIELD =>
                                        if packet_pid(1 downto 0) = "01" then
                                            next_field := TOKEN_FIELD;
                                            next_shift := "00000" & packet_token;
                                            next_bits_left := 11;
                                        elsif packet_pid(1 downto 0) = "11" then
                                            if packet_length = 0 then
                                                next_field := CRC16_FIELD;
                                                next_shift := reversed(not next_crc16);
                                                next_bits_left := 16;
                                            else
                                                next_field := DATA_FIELD;
                                                next_shift := x"00" & data_byte;
                                                next_bits_left := 8;
                                                next_bytes_taken := 1;
                                            end if;
                                        else
                                            next_field := END_OF_DATA;
                                        end if;
                                    when TOKEN_FIELD =>
                                        next_field := CRC5_FIELD;
                                        next_shift := "00000000000" & reversed(not next_crc5);
                                        next_bits_left := 5;
                                    when DATA_FIELD =>
                                        if next_bytes_taken < packet_length then
                                            next_shift := x"00" & data_byte;
                                            next_bits_left := 8;
                                            next_bytes_taken := next_bytes_taken + 1;
                                        else
                                            next_field := CRC16_FIELD;
                                            next_shift := reversed(not next_crc16);
                                            next_bits_left := 16;
                                        end if;
                                    when others =>
                                        next_field := END_OF_DATA;
                                end case;
                            end if;
                        end if;
                    when EOP_SE0_FIRST =>
                        se0 := true;
                        next_field := EOP_SE0_SECOND;
                    when EOP_SE0_SECOND =>
                        se0 := true;
                        next_field := EOP_J;
                    when EOP_J =>
                        next_level := '1';
                        next_field := RELEASE;
                    when RELEASE =>
                        next_drive := '0';
                        next_field := IDLE;
                        done_pulse <= '1';
                    when others =>
                        null;
                end case;

                if se0 then
                    line_dp <= '0';
                    line_dn <= '0';
                else
                    line_dp <= not next_level;
                    line_dn <= next_level;
                end if;
            end if;

            field <= next_field;
            shift <= next_shift;
            bits_left <= next_bits_left;
            bytes_taken <= next_bytes_taken;
            ones <= next_ones;
            level <= next_level;
            crc5 <= next_crc5;
            crc16 <= next_crc16;
            drive <= next_drive;
        end if;
    end process;

    data_index <= bytes_taken when bytes_taken < 8 else 7;
    busy <= '0' when field = IDLE else '1';
    done <= done_pulse;
    bit_tick <= tick_pulse;
    dp_out <= line_dp;
    dn_out <= line_dn;
    output_enable <= drive;
end architecture rtl;
