--! @file usb_host.vhdl
--! @brief A low-speed USB host for one device, such as a gamepad: it
--! enumerates the device, then polls its interrupt endpoint for reports
--! @details A USB root port with one low-speed device plugged straight into
--! it, and just enough of a host to read a HID device's reports. Section
--! numbers are the USB 2.0 specification's, and the HID 1.11
--! specification's for HID requests.
--!
--! **Port.** The port has 15 kΩ pull-downs on D+ and D- (outside the core),
--! so with nothing plugged in the line is SE0, and a low-speed device pulls
--! D- up, making it J (section 7.1.5.1). The host:
--!
--! 1. waits for J that lasts `attach_frames` whole frames (the attach
--!    debounce, 100 ms, section 7.1.7.3);
--! 2. resets the device with SE0 for `reset_frames` frames (50 ms from a
--!    root port, section 7.1.7.5);
--! 3. waits `recovery_frames` frames (reset recovery, 10 ms, section
--!    7.1.7.5);
--! 4. enumerates the device;
--! 5. polls it every `poll_frames` frames, and puts out each report it
--!    sends.
--!
--! From the reset on, the host sends a keep-alive at the start of every
--! frame (1 ms, section 11.8.4.1), so the device doesn't suspend (section
--! 7.1.7.6). A full-speed device (D+ pulled up) is left alone.
--!
--! SE0 for 4 bit times while the host isn't driving the line means the
--! device is gone (section 7.1.7.3), and so does `max_errors` failed
--! transactions in a row: either way the host starts again from 1, which
--! resets the device again if it's still there.
--!
--! **Enumeration.** The host makes the requests a PC makes of a HID device,
--! as control transfers (section 8.5.3) to endpoint 0, and ignores what
--! the device answers:
--!
--! | Request | Section | Setup packet |
--! |---|---|---|
--! | `GET_DESCRIPTOR`, device, 18 bytes | 9.4.3 | `80 06 00 01 00 00 12 00` |
--! | `SET_ADDRESS`, 1 | 9.4.6 | `00 05 01 00 00 00 00 00` |
--! | `GET_DESCRIPTOR`, device, 18 bytes | 9.4.3 | `80 06 00 01 00 00 12 00` |
--! | `GET_DESCRIPTOR`, configuration, 9 bytes | 9.4.3 | `80 06 00 02 00 00 09 00` |
--! | `SET_CONFIGURATION`, 1 | 9.4.7 | `00 09 01 00 00 00 00 00` |
--! | `SET_IDLE`, 0 (report only on changes), interface 0 | HID 7.2.4 | `21 0A 00 00 00 00 00 00` |
--! | `GET_DESCRIPTOR`, HID report, 64 bytes | HID 7.1.1 | `81 06 00 22 00 00 40 00` |
--!
--! The first request goes to address 0, the rest to address 1. Each one
--! has a setup stage (`SETUP` and `DATA0`), a data stage if the device has
--! something to send (`IN`s, from `DATA1`, until a short packet or all the
--! bytes asked for), and a status stage (a `DATA1` the other way, with no
--! data). A request the device stalls is skipped: some don't take
--! `SET_IDLE`. The host then waits `request_gap_frames` frames, at least the
--! 2 ms a device has to take up its new address (section 9.2.6.3).
--!
--! **Polling.** The host sends `IN` to address 1, `interrupt_endpoint`,
--! starting from `DATA0` (section 8.6). Each data packet with the expected
--! toggle comes out on `report_data`, with a pulse of `report_valid`. One with the
--! other toggle is a repeat, sent again because the device missed the
--! host's `ACK`: it gets another `ACK`, and is dropped. A `NAK` (nothing new)
--! leaves `report_data` as it was. Polling faster than the endpoint's `bInterval`
--! asks for is allowed (section 5.7.4).
--!
--! **Transactions.** Each frame has at most one transaction, after the
--! keep-alive, so it always ends well before the next frame. The host
--! counts bit times with the @ref usb_transmitter's `bit_tick`:
--!
--! - a packet the host sends straight after another starts 3 bit times
--!   after the first lets go of the line;
--! - a response that hasn't started 16 bit times after the host let go of
--!   the line (17 after its EOP's SE0 ends) has timed out: the limit is
--!   between 16 and 18 (section 7.1.19.1);
--! - the host's `ACK` starts 2 to 4 bit times after the data packet it
--!   answers, within the 7.5 allowed (section 7.1.18.1).
--!
--! **Clock.** Any clock at least 4 times the bit rate, at `clock_frequency`.
--! Bit times and frames come from phase accumulators, so they're right on
--! average for any clock. The pins go through two registers inside the
--! @ref usb_receiver, and the outputs come from registers.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

use work.usb_definitions.all;

entity usb_host is
    generic (
        --! The clock's frequency, in Hz: at least 4 times the bit rate. The
        --! default is the ULX3S target's metaclock.
        clock_frequency: positive := 42_857_143;
        --! Frames a second
        frame_rate: positive := 1000;
        --! Frames of J before the host resets the device
        attach_frames: positive := 100;
        --! Frames the reset lasts
        reset_frames: positive := 50;
        --! Frames between the reset and the first request
        recovery_frames: positive := 10;
        --! Frames between requests
        request_gap_frames: positive := 3;
        --! Frames between polls
        poll_frames: positive := 4;
        --! The endpoint the host polls
        interrupt_endpoint: natural range 0 to 15 := 1;
        --! Failed transactions in a row that make the host start again
        max_errors: positive := 3
    );
    port (
        clock: in std_ulogic;
        --! Synchronous: starts again from waiting for a device
        reset: in std_ulogic;
        --! The pins
        dp_in: in std_ulogic;
        dn_in: in std_ulogic;
        dp_out: out std_ulogic;
        dn_out: out std_ulogic;
        --! High while the host drives the pins
        output_enable: out std_ulogic;
        --! High while the host polls the device
        connected: out std_ulogic;
        --! The last report: byte n in bits 8n + 7 to 8n
        report_data: out std_ulogic_vector(63 downto 0);
        --! How many bytes long the last report was
        report_length: out natural range 0 to 8;
        --! Pulses with each new report
        report_valid: out std_ulogic
    );
end entity usb_host;

architecture rtl of usb_host is
    component usb_transmitter is
        generic (
            clock_frequency: positive
        );
        port (
            clock: in std_ulogic;
            send: in std_ulogic;
            send_keep_alive: in std_ulogic;
            pid: in std_ulogic_vector(3 downto 0);
            address: in std_ulogic_vector(6 downto 0);
            endpoint: in std_ulogic_vector(3 downto 0);
            data_length: in natural range 0 to 8;
            data_index: out natural range 0 to 7;
            data_byte: in std_ulogic_vector(7 downto 0);
            busy: out std_ulogic;
            done: out std_ulogic;
            bit_tick: out std_ulogic;
            dp_out: out std_ulogic;
            dn_out: out std_ulogic;
            output_enable: out std_ulogic
        );
    end component;
    component usb_receiver is
        generic (
            clock_frequency: positive
        );
        port (
            clock: in std_ulogic;
            enable: in std_ulogic;
            dp_in: in std_ulogic;
            dn_in: in std_ulogic;
            line_state: out std_ulogic_vector(1 downto 0);
            active: out std_ulogic;
            byte_valid: out std_ulogic;
            byte_index: out natural range 0 to 7;
            byte_data: out std_ulogic_vector(7 downto 0);
            packet_end: out std_ulogic;
            packet_ok: out std_ulogic;
            packet_pid: out std_ulogic_vector(3 downto 0);
            packet_length: out natural range 0 to 8
        );
    end component;
    for transmitter: usb_transmitter use entity work.usb_transmitter;
    for receiver: usb_receiver use entity work.usb_receiver;

    -- #region Requests
    type setup_packet_t is array (0 to 7) of std_ulogic_vector(7 downto 0);
    type requests_t is array (natural range <>) of setup_packet_t;
    constant REQUESTS: requests_t := (
        (x"80", x"06", x"00", x"01", x"00", x"00", x"12", x"00"),
        (x"00", x"05", x"01", x"00", x"00", x"00", x"00", x"00"),
        (x"80", x"06", x"00", x"01", x"00", x"00", x"12", x"00"),
        (x"80", x"06", x"00", x"02", x"00", x"00", x"09", x"00"),
        (x"00", x"09", x"01", x"00", x"00", x"00", x"00", x"00"),
        (x"21", x"0A", x"00", x"00", x"00", x"00", x"00", x"00"),
        (x"81", x"06", x"00", x"22", x"00", x"00", x"40", x"00")
    );
    constant LAST_REQUEST: natural := REQUESTS'length - 1;

    --! The data stage's length: wLength, at most 255 bytes
    function requested_length(request: setup_packet_t) return natural is
    begin
        return to_integer(unsigned(request(6)));
    end function;

    --! Whether the request has a data stage from the device
    function has_data_in(request: setup_packet_t) return boolean is
    begin
        return request(0)(7) = '1' and requested_length(request) > 0;
    end function;

    function is_set_address(request: setup_packet_t) return boolean is
    begin
        return request(0) = x"00" and request(1) = x"05";
    end function;
    -- #endregion

    function maximum(a, b: natural) return natural is
    begin
        if a > b then
            return a;
        end if;
        return b;
    end function;

    constant MAX_FRAMES: positive := maximum(
        maximum(attach_frames, reset_frames),
        maximum(maximum(recovery_frames, request_gap_frames), poll_frames)
    );
    --! SE0 this many clocks while the host isn't driving means a detach: 4
    --! bit times, longer than an EOP's 2
    constant DETACH_CLOCKS: positive := (4 * clock_frequency) / LOW_SPEED_BIT_RATE;
    --! Bit times after the host lets go of the line that a response has to
    --! start in
    constant RESPONSE_TIMEOUT: positive := 16;
    --! Bit times after the host lets go of the line, or after the end of a
    --! packet it answers, before it sends its next packet: it starts on the
    --! bit time after
    constant PACKET_GAP: positive := 2;
    --! Bit times a transaction step can last at most, whatever the line does
    constant STEP_LIMIT: positive := 255;

    -- #region Transmitter and receiver
    signal tx_send: std_ulogic := '0';
    signal tx_send_keep_alive: std_ulogic := '0';
    signal tx_pid: std_ulogic_vector(3 downto 0) := (others => '0');
    signal tx_endpoint: std_ulogic_vector(3 downto 0) := (others => '0');
    signal tx_length: natural range 0 to 8 := 0;
    signal tx_data_index: natural range 0 to 7;
    signal tx_data_byte: std_ulogic_vector(7 downto 0);
    signal tx_busy: std_ulogic;
    signal tx_done: std_ulogic;
    signal tx_bit_tick: std_ulogic;
    signal tx_dp: std_ulogic;
    signal tx_dn: std_ulogic;
    signal tx_output_enable: std_ulogic;

    signal rx_enable: std_ulogic;
    signal rx_line_state: std_ulogic_vector(1 downto 0);
    signal rx_active: std_ulogic;
    signal rx_byte_valid: std_ulogic;
    signal rx_byte_index: natural range 0 to 7;
    signal rx_byte_data: std_ulogic_vector(7 downto 0);
    signal rx_packet_end: std_ulogic;
    signal rx_packet_ok: std_ulogic;
    signal rx_packet_pid: std_ulogic_vector(3 downto 0);
    signal rx_packet_length: natural range 0 to 8;
    -- #endregion

    -- #region Transactions
    type step_t is (
        STEP_IDLE,
        STEP_KEEP_ALIVE,
        STEP_TOKEN_GAP,
        STEP_TOKEN,
        STEP_DATA_GAP,
        STEP_OUT_DATA,
        STEP_AWAIT_HANDSHAKE,
        STEP_AWAIT_DATA,
        STEP_ACK_GAP,
        STEP_ACK
    );
    type result_t is (RESULT_ACK, RESULT_REPEAT, RESULT_NAK, RESULT_STALL, RESULT_ERROR);

    signal step: step_t := STEP_IDLE;
    --! Bit times since the step started
    signal ticks: natural range 0 to STEP_LIMIT := 0;
    --! Starts a frame's job: a keep-alive, then the transaction if
    --! `job_transaction`
    signal job_start: std_ulogic := '0';
    signal job_transaction: std_ulogic := '0';
    --! The transaction: its token's PID and endpoint, the data packet the
    --! host sends after an `OUT` or `SETUP` token, and the toggle it expects
    --! after an `IN` token
    signal transaction_token: std_ulogic_vector(3 downto 0) := PID_SETUP;
    signal transaction_endpoint: std_ulogic_vector(3 downto 0) := (others => '0');
    signal transaction_data_pid: std_ulogic_vector(3 downto 0) := PID_DATA0;
    signal transaction_length: natural range 0 to 8 := 0;
    signal transaction_toggle: std_ulogic := '0';
    --! Pulses at the end of a job with a transaction, with its result
    signal job_done: std_ulogic := '0';
    signal result: result_t := RESULT_ERROR;
    signal received: std_ulogic_vector(63 downto 0) := (others => '0');
    signal received_length: natural range 0 to 8 := 0;
    -- #endregion

    -- #region Port and requests
    type port_state_t is (PORT_DETACHED, PORT_RESETTING, PORT_RECOVERING, PORT_ENUMERATING, PORT_POLLING);
    type stage_t is (SETUP_STAGE, DATA_STAGE, STATUS_STAGE, REQUEST_GAP);

    signal port_state: port_state_t := PORT_DETACHED;
    --! Counts `frame_rate` per clock, wrapping at `clock_frequency` at the
    --! start of each frame
    signal frame_phase: natural range 0 to clock_frequency - 1 := 0;
    signal frame_count: natural range 0 to MAX_FRAMES := 0;
    --! High if the line has left J in this frame
    signal left_j: std_ulogic := '1';
    signal se0_clocks: natural range 0 to DETACH_CLOCKS := 0;
    signal errors: natural range 0 to max_errors := 0;

    signal request: natural range 0 to LAST_REQUEST := 0;
    signal stage: stage_t := SETUP_STAGE;
    signal device_address: std_ulogic_vector(6 downto 0) := (others => '0');
    --! The data stage's toggle, and the bytes it's had
    signal data_toggle: std_ulogic := '1';
    signal data_received: natural range 0 to 255 := 0;
    signal poll_toggle: std_ulogic := '0';

    signal report_out: std_ulogic_vector(63 downto 0) := (others => '0');
    signal report_length_out: natural range 0 to 8 := 0;
    signal report_pulse: std_ulogic := '0';
    -- #endregion

    -- #region Pins
    signal pin_dp: std_ulogic := '0';
    signal pin_dn: std_ulogic := '0';
    signal pin_output_enable: std_ulogic := '0';
    -- #endregion
begin
    transmitter: usb_transmitter
        generic map (clock_frequency => clock_frequency)
        port map (
            clock => clock,
            send => tx_send,
            send_keep_alive => tx_send_keep_alive,
            pid => tx_pid,
            address => device_address,
            endpoint => tx_endpoint,
            data_length => tx_length,
            data_index => tx_data_index,
            data_byte => tx_data_byte,
            busy => tx_busy,
            done => tx_done,
            bit_tick => tx_bit_tick,
            dp_out => tx_dp,
            dn_out => tx_dn,
            output_enable => tx_output_enable
        );

    -- The only data packets the host sends with data are setup packets
    tx_data_byte <= REQUESTS(request)(tx_data_index);

    receiver: usb_receiver
        generic map (clock_frequency => clock_frequency)
        port map (
            clock => clock,
            enable => rx_enable,
            dp_in => dp_in,
            dn_in => dn_in,
            line_state => rx_line_state,
            active => rx_active,
            byte_valid => rx_byte_valid,
            byte_index => rx_byte_index,
            byte_data => rx_byte_data,
            packet_end => rx_packet_end,
            packet_ok => rx_packet_ok,
            packet_pid => rx_packet_pid,
            packet_length => rx_packet_length
        );

    rx_enable <= '1' when tx_busy = '0' and port_state /= PORT_RESETTING else '0';

    --! Runs each frame's job: a keep-alive, then a transaction
    transactions: process(clock)
        procedure finish(job_result: result_t) is
        begin
            result <= job_result;
            job_done <= '1';
            step <= STEP_IDLE;
        end procedure;
    begin
        if rising_edge(clock) then
            tx_send <= '0';
            tx_send_keep_alive <= '0';
            job_done <= '0';
            if tx_bit_tick = '1' and ticks < STEP_LIMIT then
                ticks <= ticks + 1;
            end if;

            if reset = '1' then
                step <= STEP_IDLE;
            else
                case step is
                    when STEP_IDLE =>
                        if job_start = '1' then
                            tx_send_keep_alive <= '1';
                            step <= STEP_KEEP_ALIVE;
                        end if;

                    when STEP_KEEP_ALIVE =>
                        if tx_done = '1' then
                            if job_transaction = '1' then
                                ticks <= 0;
                                step <= STEP_TOKEN_GAP;
                            else
                                step <= STEP_IDLE;
                            end if;
                        end if;

                    when STEP_TOKEN_GAP =>
                        if ticks = PACKET_GAP then
                            tx_pid <= transaction_token;
                            tx_endpoint <= transaction_endpoint;
                            tx_send <= '1';
                            step <= STEP_TOKEN;
                        end if;

                    when STEP_TOKEN =>
                        if tx_done = '1' then
                            ticks <= 0;
                            if transaction_token = PID_IN then
                                received <= (others => '0');
                                step <= STEP_AWAIT_DATA;
                            else
                                step <= STEP_DATA_GAP;
                            end if;
                        end if;

                    when STEP_DATA_GAP =>
                        if ticks = PACKET_GAP then
                            tx_pid <= transaction_data_pid;
                            tx_length <= transaction_length;
                            tx_send <= '1';
                            step <= STEP_OUT_DATA;
                        end if;

                    when STEP_OUT_DATA =>
                        if tx_done = '1' then
                            ticks <= 0;
                            step <= STEP_AWAIT_HANDSHAKE;
                        end if;

                    when STEP_AWAIT_HANDSHAKE =>
                        if rx_packet_end = '1' then
                            if rx_packet_ok = '0' then
                                finish(RESULT_ERROR);
                            elsif rx_packet_pid = PID_ACK then
                                finish(RESULT_ACK);
                            elsif rx_packet_pid = PID_NAK then
                                finish(RESULT_NAK);
                            elsif rx_packet_pid = PID_STALL then
                                finish(RESULT_STALL);
                            else
                                finish(RESULT_ERROR);
                            end if;
                        elsif (rx_active = '0' and ticks >= RESPONSE_TIMEOUT) or ticks = STEP_LIMIT then
                            finish(RESULT_ERROR);
                        end if;

                    when STEP_AWAIT_DATA =>
                        if rx_byte_valid = '1' then
                            for i in 0 to 7 loop
                                if rx_byte_index = i then
                                    received(8 * i + 7 downto 8 * i) <= rx_byte_data;
                                end if;
                            end loop;
                        end if;
                        if rx_packet_end = '1' then
                            if rx_packet_ok = '1' and (rx_packet_pid = PID_DATA0 or rx_packet_pid = PID_DATA1) then
                                -- Bit 3 of a data PID is its toggle
                                if rx_packet_pid(3) = transaction_toggle then
                                    result <= RESULT_ACK;
                                else
                                    result <= RESULT_REPEAT;
                                end if;
                                received_length <= rx_packet_length;
                                ticks <= 0;
                                step <= STEP_ACK_GAP;
                            elsif rx_packet_ok = '1' and rx_packet_pid = PID_NAK then
                                finish(RESULT_NAK);
                            elsif rx_packet_ok = '1' and rx_packet_pid = PID_STALL then
                                finish(RESULT_STALL);
                            else
                                finish(RESULT_ERROR);
                            end if;
                        elsif (rx_active = '0' and ticks >= RESPONSE_TIMEOUT) or ticks = STEP_LIMIT then
                            finish(RESULT_ERROR);
                        end if;

                    when STEP_ACK_GAP =>
                        if ticks = PACKET_GAP then
                            tx_pid <= PID_ACK;
                            tx_send <= '1';
                            step <= STEP_ACK;
                        end if;

                    when STEP_ACK =>
                        if tx_done = '1' then
                            job_done <= '1';
                            step <= STEP_IDLE;
                        end if;
                end case;
            end if;
        end if;
    end process transactions;

    --! Follows the device through attach, reset and enumeration, and gives
    --! each frame its job
    schedule: process(clock)
        variable frame_start: boolean;
        variable total: natural range 0 to 263;

        procedure fail is
        begin
            if errors = max_errors - 1 then
                port_state <= PORT_DETACHED;
                frame_count <= 0;
                left_j <= '1';
            else
                errors <= errors + 1;
            end if;
        end procedure;

        procedure next_request is
        begin
            stage <= REQUEST_GAP;
            frame_count <= 0;
        end procedure;
    begin
        if rising_edge(clock) then
            frame_start := frame_phase >= clock_frequency - frame_rate;
            if frame_start then
                frame_phase <= frame_phase + frame_rate - clock_frequency;
            else
                frame_phase <= frame_phase + frame_rate;
            end if;
            job_start <= '0';
            report_pulse <= '0';

            -- SE0 that the host isn't driving
            if rx_line_state = "00" and tx_busy = '0' and port_state /= PORT_RESETTING then
                if se0_clocks < DETACH_CLOCKS then
                    se0_clocks <= se0_clocks + 1;
                end if;
            else
                se0_clocks <= 0;
            end if;

            if reset = '1' then
                port_state <= PORT_DETACHED;
                frame_count <= 0;
                left_j <= '1';
                errors <= 0;
            else
                case port_state is
                    when PORT_DETACHED =>
                        -- Count the frames the line has been J all through
                        if rx_line_state /= "01" then
                            left_j <= '1';
                        end if;
                        if frame_start then
                            left_j <= '0';
                            if left_j = '1' or rx_line_state /= "01" then
                                frame_count <= 0;
                            elsif frame_count = attach_frames - 1 then
                                port_state <= PORT_RESETTING;
                                frame_count <= 0;
                            else
                                frame_count <= frame_count + 1;
                            end if;
                        end if;

                    when PORT_RESETTING =>
                        if frame_start then
                            if frame_count = reset_frames - 1 then
                                port_state <= PORT_RECOVERING;
                                frame_count <= 0;
                            else
                                frame_count <= frame_count + 1;
                            end if;
                        end if;

                    when PORT_RECOVERING =>
                        if se0_clocks = DETACH_CLOCKS then
                            port_state <= PORT_DETACHED;
                            frame_count <= 0;
                            left_j <= '1';
                        elsif frame_start and step = STEP_IDLE then
                            job_start <= '1';
                            job_transaction <= '0';
                            if frame_count = recovery_frames - 1 then
                                port_state <= PORT_ENUMERATING;
                                request <= 0;
                                stage <= SETUP_STAGE;
                                device_address <= (others => '0');
                                errors <= 0;
                            else
                                frame_count <= frame_count + 1;
                            end if;
                        end if;

                    when PORT_ENUMERATING =>
                        -- A transaction's result comes before the next
                        -- frame's job, which waits for the frame after if
                        -- they come at once
                        if se0_clocks = DETACH_CLOCKS then
                            port_state <= PORT_DETACHED;
                            frame_count <= 0;
                            left_j <= '1';
                        elsif job_done = '1' then
                            case result is
                                when RESULT_ACK =>
                                    errors <= 0;
                                    case stage is
                                        when SETUP_STAGE =>
                                            if has_data_in(REQUESTS(request)) then
                                                stage <= DATA_STAGE;
                                                data_toggle <= '1';
                                                data_received <= 0;
                                            else
                                                stage <= STATUS_STAGE;
                                            end if;
                                        when DATA_STAGE =>
                                            data_toggle <= not data_toggle;
                                            total := data_received + received_length;
                                            if received_length < 8 or total >= requested_length(REQUESTS(request)) then
                                                stage <= STATUS_STAGE;
                                            else
                                                data_received <= total;
                                            end if;
                                        when STATUS_STAGE =>
                                            if is_set_address(REQUESTS(request)) then
                                                device_address <= REQUESTS(request)(2)(6 downto 0);
                                            end if;
                                            next_request;
                                        when REQUEST_GAP =>
                                            null;
                                    end case;
                                when RESULT_REPEAT | RESULT_NAK =>
                                    -- Try again next frame
                                    errors <= 0;
                                when RESULT_STALL =>
                                    errors <= 0;
                                    next_request;
                                when RESULT_ERROR =>
                                    fail;
                            end case;
                        elsif frame_start and step = STEP_IDLE then
                            job_start <= '1';
                            job_transaction <= '1';
                            transaction_endpoint <= (others => '0');
                            case stage is
                                when SETUP_STAGE =>
                                    transaction_token <= PID_SETUP;
                                    transaction_data_pid <= PID_DATA0;
                                    transaction_length <= 8;
                                when DATA_STAGE =>
                                    transaction_token <= PID_IN;
                                    transaction_toggle <= data_toggle;
                                when STATUS_STAGE =>
                                    if has_data_in(REQUESTS(request)) then
                                        transaction_token <= PID_OUT;
                                        transaction_data_pid <= PID_DATA1;
                                        transaction_length <= 0;
                                    else
                                        transaction_token <= PID_IN;
                                        transaction_toggle <= '1';
                                    end if;
                                when REQUEST_GAP =>
                                    job_transaction <= '0';
                                    if frame_count = request_gap_frames - 1 then
                                        frame_count <= 0;
                                        if request = LAST_REQUEST then
                                            port_state <= PORT_POLLING;
                                            poll_toggle <= '0';
                                            errors <= 0;
                                        else
                                            request <= request + 1;
                                            stage <= SETUP_STAGE;
                                        end if;
                                    else
                                        frame_count <= frame_count + 1;
                                    end if;
                            end case;
                        end if;

                    when PORT_POLLING =>
                        if se0_clocks = DETACH_CLOCKS then
                            port_state <= PORT_DETACHED;
                            frame_count <= 0;
                            left_j <= '1';
                        elsif job_done = '1' then
                            case result is
                                when RESULT_ACK =>
                                    errors <= 0;
                                    poll_toggle <= not poll_toggle;
                                    report_out <= received;
                                    report_length_out <= received_length;
                                    report_pulse <= '1';
                                when RESULT_REPEAT | RESULT_NAK =>
                                    errors <= 0;
                                when RESULT_STALL | RESULT_ERROR =>
                                    fail;
                            end case;
                        elsif frame_start and step = STEP_IDLE then
                            job_start <= '1';
                            job_transaction <= '0';
                            if frame_count = poll_frames - 1 then
                                frame_count <= 0;
                                job_transaction <= '1';
                                transaction_token <= PID_IN;
                                transaction_endpoint <= std_ulogic_vector(to_unsigned(interrupt_endpoint, 4));
                                transaction_toggle <= poll_toggle;
                            else
                                frame_count <= frame_count + 1;
                            end if;
                        end if;
                end case;
            end if;
        end if;
    end process schedule;

    pins: process(clock)
    begin
        if rising_edge(clock) then
            if port_state = PORT_RESETTING then
                pin_dp <= '0';
                pin_dn <= '0';
                pin_output_enable <= '1';
            else
                pin_dp <= tx_dp;
                pin_dn <= tx_dn;
                pin_output_enable <= tx_output_enable;
            end if;
        end if;
    end process pins;

    dp_out <= pin_dp;
    dn_out <= pin_dn;
    output_enable <= pin_output_enable;
    connected <= '1' when port_state = PORT_POLLING else '0';
    report_data <= report_out;
    report_length <= report_length_out;
    report_valid <= report_pulse;
end architecture rtl;
