--! @file tmds_encoder.vhdl
--! @brief Encodes one TMDS channel's 8-bit video or 2-bit control data
--! @details Each TMDS clock, encodes a byte of video data into a 10-bit
--! character, following the DVI 1.0 specification's encoding algorithm, or,
--! while `video_data_enable` is low, two control bits into one of the four
--! control characters.
--!
--! Video characters are transition-minimized (XOR or XNOR encoded, whichever
--! has fewer transitions) and then DC-balanced: the encoder keeps a running
--! count of the ones it has sent minus the zeros, and inverts a character's
--! low 8 bits when that brings the count back towards zero. Control periods
--! reset the count.
--!
--! Bit 0 of `output_signal` is the first bit on the wire. Serializing it is
--! @ref tmds_serializer's job.
--!
--! Every input must be driven: with `video_data_enable` low and
--! `control_data` undriven, the encoder outputs don't-cares in simulation,
--! and garbage on real hardware.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity tmds_encoder is
    port (
        --! The TMDS clock, one cycle per character (the pixel clock)
        tmds_clock: in std_ulogic;
        --! The 8-bit video data to encode
        video_data: in std_ulogic_vector(7 downto 0);
        --! The two control bits, C1 and C0
        control_data: in std_ulogic_vector(1 downto 0);
        --! Whether to send video data (high) or control data (low)
        video_data_enable: in std_ulogic;
        --! The encoded 10-bit character, ready for transmission
        output_signal: out std_ulogic_vector(9 downto 0) := (others => '0')
    );
end tmds_encoder;

architecture rtl of tmds_encoder is
    component bit_counter
    port (
        input_data: in std_ulogic_vector(7 downto 0);
        count: out integer range 0 to 8
    );
    end component;

    --! Turns a single bit into an integer, for the disparity arithmetic
    function std_ulogic_to_signed(u: std_ulogic) return integer is
    begin
        if u = '1' then
            return 1;
        else
            return 0;
        end if;
    end function;

    for counter_input: bit_counter use entity work.bit_counter;
    for counter_balance: bit_counter use entity work.bit_counter;

    --! The number of ones in the video data
    signal n_1s: integer range 0 to 8;
    --! The transition-minimized video data, `q_m` in the DVI spec. Bit 8 is
    --! set for XOR encoding and clear for XNOR.
    signal video_data_wire: std_ulogic_vector(8 downto 0);
    --! The number of ones in `q_m`'s low 8 bits
    signal n_1s_video_data: integer range 0 to 8;
    --! `q_m`'s ones minus 4: half of its ones minus its zeros
    signal video_data_balance: signed(4 downto 0);
    --! Half the running disparity (`Cnt` in the DVI spec): the ones sent minus
    --! the zeros, since the last control period. `Cnt` is always even.
    signal dc_bias: signed(4 downto 0) := (others => '0');
begin
    counter_input: bit_counter port map (input_data => video_data, count => n_1s);
    counter_balance: bit_counter port map (input_data => video_data_wire(7 downto 0), count => n_1s_video_data);

    video_data_balance <= to_signed(n_1s_video_data, video_data_balance'length) - 4;

    encode_data: process(n_1s, video_data, video_data_wire)
        variable use_xnor_encoding: std_ulogic := '0';
    begin
        if (n_1s > 4) or ((n_1s = 4) and (video_data(0) = '0')) then
            use_xnor_encoding := '1';
        else
            use_xnor_encoding := '0';
        end if;
        for i in video_data_wire'range loop
            case i is
                when 0 => video_data_wire(0) <= video_data(0);
                when 8 => video_data_wire(8) <= not use_xnor_encoding;
                when others => video_data_wire(i) <= video_data_wire(i - 1) xor video_data(i) xor use_xnor_encoding;
            end case;
        end loop;
    end process encode_data;

    output_encoder: process(tmds_clock)
    begin
        if rising_edge(tmds_clock) then
            if video_data_enable = '0' then
                case control_data is
                    when "00" =>
                        output_signal <= "1101010100";
                    when "01" =>
                        output_signal <= "0010101011";
                    when "10" =>
                        output_signal <= "0101010100";
                    when "11" =>
                        output_signal <= "1010101011";
                    when others =>
                        output_signal <= (others => '-');
                end case;
                dc_bias <= to_signed(0, dc_bias'length);
            else
                if dc_bias = 0 or video_data_balance = 0 then
                    -- No disparity so far, or q_m is balanced: invert q_m
                    -- only to undo XNOR encoding
                    if video_data_wire(8) = '0' then
                        output_signal <= "10" & not video_data_wire(7 downto 0);
                        dc_bias <= dc_bias - video_data_balance;
                    else
                        output_signal <= "01" & video_data_wire(7 downto 0);
                        dc_bias <= dc_bias + video_data_balance;
                    end if;
                elsif (dc_bias(dc_bias'left) = '0' and video_data_balance(video_data_balance'left) = '0')
                   or (dc_bias(dc_bias'left) = '1' and video_data_balance(video_data_balance'left) = '1')
                then
                    -- q_m would add to the disparity, so invert it
                    output_signal <= '1' & video_data_wire(8) & not video_data_wire(7 downto 0);
                    dc_bias <= dc_bias + std_ulogic_to_signed(video_data_wire(8)) - video_data_balance;
                else
                    output_signal <= '0' & video_data_wire;
                    dc_bias <= dc_bias - std_ulogic_to_signed(not video_data_wire(8)) + video_data_balance;
                end if;
            end if;
        end if;
    end process output_encoder;
end rtl;
