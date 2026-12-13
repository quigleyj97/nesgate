--! @file usb_receiver.vhdl
--! @brief Receives low-speed USB packets from D+ and D-
--! @details Undoes what the @ref usb_transmitter does, for the packets a
--! device sends a host: data and handshakes. Section numbers are the USB 2.0
--! specification's.
--!
--! **Line.** D+ and D- each go through two registers on the clock first, so
--! they can come straight from the pins. `line_state` is the result: (D+,
--! D-), so J is `01`, K is `10` and SE0 is `00` at low speed.
--!
--! **Bit timing.** A device's clock is its own (low speed allows it 1.5%,
--! section 7.1.11), so the receiver follows the line: every change of the
--! line state starts a new half bit time, at the end of which it samples
--! the line, and then every bit time after that until the next change. Bit
--! stuffing (section 7.1.9) makes sure the line changes at least every seven
--! bits.
--!
--! **Packet.** While `enable` is high, a change from an idle J to K starts a
--! packet (section 7.1.7.1, Table 7-2). The receiver then:
--!
--! - decodes NRZI (section 7.1.8): a bit is a one if the line didn't change
--!   from the last sample, a zero if it did;
--! - waits out the SYNC pattern's zeros (section 7.1.10), up to the one that
--!   ends it;
--! - drops the zero after every six ones in a row, and calls it an error if
--!   it's a one (section 7.1.9);
--! - takes bytes low bit first: the PID byte, then the rest, over which it
--!   runs the CRC16;
--! - ends the packet at the EOP: SE0, then J (section 7.1.13.2).
--!
--! `packet_end` then pulses, with `packet_pid`, and `packet_ok` high if the
--! packet is whole and right:
--!
--! - a whole number of bytes, and the PID byte's check bits the PID's
--!   complement (section 8.3.1);
--! - a data packet (`DATA0`, `DATA1`): no more than 8 bytes of data (low
--!   speed's most, sections 5.5.3 and 5.7.3) and a CRC16 that leaves the checker with
--!   its residual (section 8.3.5);
--! - a handshake (`ACK`, `NAK`, `STALL`): the PID byte alone.
--!
--! Anything else, a token among them, isn't OK. So are packets with a
--! stuffing error, an SE1 or too many bytes: the receiver ignores the line
--! after one until it's idle again (an EOP, or J for 8 bit times), and then
--! ends it with `packet_end`.
--!
--! **Data.** A data packet's bytes come out as they arrive, each with a pulse
--! of `byte_valid`, but two bytes late, so that the CRC's two bytes never
--! come out: `byte_index` counts from the first byte after the PID.
--! `packet_length` is how many came out. Whether they were right is up to
--! `packet_ok`.

library ieee;
use ieee.std_logic_1164.all;

use work.usb_definitions.all;

entity usb_receiver is
    generic (
        --! The clock's frequency, in Hz: at least 4 times the bit rate. The
        --! default is the ULX3S target's metaclock.
        clock_frequency: positive := 42_857_143
    );
    port (
        clock: in std_ulogic;
        --! High to receive. While low, the receiver drops any packet it's in.
        enable: in std_ulogic;
        dp_in: in std_ulogic;
        dn_in: in std_ulogic;
        --! D+ and D-, synchronized to the clock
        line_state: out std_ulogic_vector(1 downto 0);
        --! High from the start of a packet until its end
        active: out std_ulogic;
        --! Pulses with each data byte
        byte_valid: out std_ulogic;
        byte_index: out natural range 0 to 7;
        byte_data: out std_ulogic_vector(7 downto 0);
        --! Pulses at the end of each packet
        packet_end: out std_ulogic;
        packet_ok: out std_ulogic;
        packet_pid: out std_ulogic_vector(3 downto 0);
        --! How many data bytes came out
        packet_length: out natural range 0 to 8
    );
end entity usb_receiver;

architecture rtl of usb_receiver is
    type state_t is (IDLE, SYNC_PATTERN, PACKET, END_OF_PACKET, DISCARD);

    constant J: std_ulogic_vector(1 downto 0) := "01";
    constant K: std_ulogic_vector(1 downto 0) := "10";
    constant SE0: std_ulogic_vector(1 downto 0) := "00";
    --! PID, then 8 data bytes and the CRC16
    constant MAX_BYTES: positive := 11;

    -- #region Line
    signal dp_meta: std_ulogic := '0';
    signal dn_meta: std_ulogic := '0';
    --! The line state, synchronized: (D+, D-)
    signal line: std_ulogic_vector(1 downto 0) := SE0;
    --! `line` a clock ago
    signal line_last: std_ulogic_vector(1 downto 0) := SE0;
    --! High once the line is J, low once it's K: so the line was idle
    --! before a K that starts a packet
    signal was_j: std_ulogic := '0';
    --! Counts `LOW_SPEED_BIT_RATE` per clock, wrapping at `clock_frequency`
    --! at each sample
    signal phase: natural range 0 to clock_frequency - 1 := 0;
    -- #endregion

    signal state: state_t := IDLE;
    --! The line at the last sample: '1' for J, '0' for K
    signal last_level: std_ulogic := '1';
    signal ones: natural range 0 to 6 := 0;
    --! The byte so far, its last bit in bit 7
    signal shift: std_ulogic_vector(7 downto 0) := (others => '0');
    signal bit_count: natural range 0 to 7 := 0;
    --! The whole bytes received, the PID byte among them
    signal byte_count: natural range 0 to MAX_BYTES := 0;
    signal pid_byte: std_ulogic_vector(7 downto 0) := (others => '0');
    --! The last two bytes, which might be the CRC: the last in `held_last`
    signal held_last: std_ulogic_vector(7 downto 0) := (others => '0');
    signal held_before: std_ulogic_vector(7 downto 0) := (others => '0');
    signal crc: std_ulogic_vector(15 downto 0) := (others => '1');
    --! SE0 samples in the EOP
    signal se0_samples: natural range 0 to 3 := 0;
    --! Discarding: an SE0 has been seen, and J samples in a row
    signal discard_se0: std_ulogic := '0';
    signal discard_j: natural range 0 to 7 := 0;

    signal valid_pulse: std_ulogic := '0';
    signal index_out: natural range 0 to 7 := 0;
    signal data_out: std_ulogic_vector(7 downto 0) := (others => '0');
    signal end_pulse: std_ulogic := '0';
    signal ok_out: std_ulogic := '0';
    signal pid_out: std_ulogic_vector(3 downto 0) := (others => '0');
    signal length_out: natural range 0 to 8 := 0;
begin
    process(clock)
        variable sample: boolean;
        variable level: std_ulogic;
        variable data_bit: std_ulogic;
        variable next_shift: std_ulogic_vector(7 downto 0);
        variable is_data: boolean;
        variable is_handshake: boolean;
    begin
        if rising_edge(clock) then
            dp_meta <= dp_in;
            dn_meta <= dn_in;
            line <= dp_meta & dn_meta;
            line_last <= line;

            if line = J then
                was_j <= '1';
            elsif line = K then
                was_j <= '0';
            end if;

            -- Each change of the line starts a half bit time
            sample := false;
            if line /= line_last then
                phase <= clock_frequency / 2;
            elsif phase >= clock_frequency - LOW_SPEED_BIT_RATE then
                phase <= phase + LOW_SPEED_BIT_RATE - clock_frequency;
                sample := true;
            else
                phase <= phase + LOW_SPEED_BIT_RATE;
            end if;

            valid_pulse <= '0';
            end_pulse <= '0';
            level := line(0);
            data_bit := '0';
            if level = last_level then
                data_bit := '1';
            end if;

            if enable = '0' then
                state <= IDLE;
            else
                case state is
                    when IDLE =>
                        if line = K and was_j = '1' then
                            state <= SYNC_PATTERN;
                            last_level <= '1';
                        end if;

                    when SYNC_PATTERN =>
                        if sample then
                            if line = J or line = K then
                                last_level <= level;
                                if data_bit = '1' then
                                    -- The one that ends SYNC counts toward
                                    -- stuffing
                                    state <= PACKET;
                                    ones <= 1;
                                    bit_count <= 0;
                                    byte_count <= 0;
                                    crc <= (others => '1');
                                end if;
                            else
                                state <= DISCARD;
                                discard_se0 <= '0';
                                discard_j <= 0;
                            end if;
                        end if;

                    when PACKET =>
                        if sample then
                            if line = SE0 then
                                state <= END_OF_PACKET;
                                se0_samples <= 1;
                            elsif line /= J and line /= K then
                                state <= DISCARD;
                                discard_se0 <= '0';
                                discard_j <= 0;
                            elsif ones = 6 then
                                -- A stuffed bit, which must be a zero
                                last_level <= level;
                                ones <= 0;
                                if data_bit = '1' then
                                    state <= DISCARD;
                                    discard_se0 <= '0';
                                    discard_j <= 0;
                                end if;
                            else
                                last_level <= level;
                                if data_bit = '1' then
                                    ones <= ones + 1;
                                else
                                    ones <= 0;
                                end if;
                                if byte_count >= 1 then
                                    crc <= crc_step(crc, data_bit, CRC16_POLYNOMIAL);
                                end if;
                                next_shift := data_bit & shift(7 downto 1);
                                shift <= next_shift;
                                if bit_count = 7 then
                                    bit_count <= 0;
                                    if byte_count = MAX_BYTES then
                                        state <= DISCARD;
                                        discard_se0 <= '0';
                                        discard_j <= 0;
                                    else
                                        if byte_count = 0 then
                                            pid_byte <= next_shift;
                                        else
                                            if byte_count >= 3 then
                                                -- Two bytes have come after
                                                -- this one, so it isn't the
                                                -- CRC
                                                valid_pulse <= '1';
                                                index_out <= byte_count - 3;
                                                data_out <= held_before;
                                            end if;
                                            held_before <= held_last;
                                            held_last <= next_shift;
                                        end if;
                                        byte_count <= byte_count + 1;
                                    end if;
                                else
                                    bit_count <= bit_count + 1;
                                end if;
                            end if;
                        end if;

                    when END_OF_PACKET =>
                        if sample then
                            if line = SE0 then
                                if se0_samples = 3 then
                                    state <= DISCARD;
                                    discard_se0 <= '1';
                                    discard_j <= 0;
                                else
                                    se0_samples <= se0_samples + 1;
                                end if;
                            elsif line = J then
                                is_data := pid_byte(1 downto 0) = "11";
                                is_handshake := pid_byte(1 downto 0) = "10";
                                end_pulse <= '1';
                                pid_out <= pid_byte(3 downto 0);
                                ok_out <= '0';
                                length_out <= 0;
                                if bit_count = 0 and byte_count >= 1
                                    and pid_byte(7 downto 4) = not pid_byte(3 downto 0) then
                                    if is_data and byte_count >= 3 then
                                        length_out <= byte_count - 3;
                                        if crc = CRC16_RESIDUAL then
                                            ok_out <= '1';
                                        end if;
                                    elsif is_handshake and byte_count = 1 then
                                        ok_out <= '1';
                                    end if;
                                end if;
                                state <= IDLE;
                            else
                                state <= DISCARD;
                                discard_se0 <= '0';
                                discard_j <= 0;
                            end if;
                        end if;

                    when DISCARD =>
                        -- Wait for the line to go idle: an EOP, or J for
                        -- longer than a packet ever leaves it
                        if sample then
                            if line = SE0 then
                                discard_se0 <= '1';
                                discard_j <= 0;
                            elsif line = J then
                                if discard_se0 = '1' or discard_j = 7 then
                                    end_pulse <= '1';
                                    ok_out <= '0';
                                    pid_out <= pid_byte(3 downto 0);
                                    length_out <= 0;
                                    state <= IDLE;
                                else
                                    discard_j <= discard_j + 1;
                                end if;
                            else
                                discard_j <= 0;
                            end if;
                        end if;
                end case;
            end if;
        end if;
    end process;

    line_state <= line;
    active <= '0' when state = IDLE else '1';
    byte_valid <= valid_pulse;
    byte_index <= index_out;
    byte_data <= data_out;
    packet_end <= end_pulse;
    packet_ok <= ok_out;
    packet_pid <= pid_out;
    packet_length <= length_out;
end architecture rtl;
