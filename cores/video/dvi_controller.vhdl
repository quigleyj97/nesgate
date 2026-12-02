--! @file dvi_controller.vhdl
--! @brief Sends 24-bit pixels over DVI's three TMDS channels (unfinished)
--! @details Divides the bit clock by 10 to make the TMDS clock, encodes each
--! colour with a @ref tmds_encoder and serializes it with a
--! @ref tmds_serializer, one per channel: blue on channel 0, green on 1 and
--! red on 2.
--!
--! This is a scaffold. It sends video data on every character, with no
--! blanking, sync or control periods, it doesn't drive the TMDS clock pair,
--! and `x` and `y` aren't driven yet. See @ref DVI.
--!
--! Timing: `video_data` is sampled on the 5th bit clock edge of each
--! character (when the TMDS clock rises), and the serializers start sending
--! it from the 11th, the first edge of the next character.

library ieee;
use ieee.std_logic_1164.all;

entity dvi_controller is
    port (
        --! The bit clock, 10 times the pixel (TMDS) clock
        bit_clock: in std_ulogic;
        --! The pixel to send: red in bits 23-16, green in 15-8, blue in 7-0
        video_data: in std_ulogic_vector(23 downto 0);
        --! The three channels' differential pairs: blue (channel 0) in bits
        --! 1-0, green in 3-2, red in 5-4. The lower bit of each pair is the
        --! positive line.
        differential_output: out std_ulogic_vector(5 downto 0);
        --! The X position of the next pixel to be output. Values may be
        --! outside the display area: these are the blanking intervals. Not
        --! driven yet.
        x: out integer range 0 to 256;
        --! Same as the X position, but vertically. Not driven yet.
        y: out integer range 0 to 240
    );
end dvi_controller;

architecture rtl of dvi_controller is
    component tmds_encoder
    port (
        tmds_clock: in std_ulogic;
        video_data: in std_ulogic_vector(7 downto 0);
        control_data: in std_ulogic_vector(1 downto 0);
        video_data_enable: in std_ulogic;
        output_signal: out std_ulogic_vector(9 downto 0)
    );
    end component;

    component tmds_serializer
    port (
        bit_clock: in std_ulogic;
        tmds_word: in std_ulogic_vector(9 downto 0);
        differential_output: out std_ulogic_vector(1 downto 0)
    );
    end component;

    for red_tmds_encoder: tmds_encoder use entity work.tmds_encoder;
    for green_tmds_encoder: tmds_encoder use entity work.tmds_encoder;
    for blue_tmds_encoder: tmds_encoder use entity work.tmds_encoder;
    for red_tmds_serializer: tmds_serializer use entity work.tmds_serializer;
    for green_tmds_serializer: tmds_serializer use entity work.tmds_serializer;
    for blue_tmds_serializer: tmds_serializer use entity work.tmds_serializer;

    --! The bit clock divided by 10: one cycle per character
    signal tmds_clock: std_ulogic := '0';
    signal red_tmds_word: std_ulogic_vector(9 downto 0);
    signal green_tmds_word: std_ulogic_vector(9 downto 0);
    signal blue_tmds_word: std_ulogic_vector(9 downto 0);
begin
    red_tmds_encoder: tmds_encoder port map (
        tmds_clock => tmds_clock,
        video_data => video_data(23 downto 16),
        control_data => "00",
        video_data_enable => '1',
        output_signal => red_tmds_word
    );
    green_tmds_encoder: tmds_encoder port map (
        tmds_clock => tmds_clock,
        video_data => video_data(15 downto 8),
        control_data => "00",
        video_data_enable => '1',
        output_signal => green_tmds_word
    );
    blue_tmds_encoder: tmds_encoder port map (
        tmds_clock => tmds_clock,
        video_data => video_data(7 downto 0),
        control_data => "00",
        video_data_enable => '1',
        output_signal => blue_tmds_word
    );
    red_tmds_serializer: tmds_serializer port map (
        bit_clock => bit_clock,
        tmds_word => red_tmds_word,
        differential_output => differential_output(5 downto 4)
    );
    green_tmds_serializer: tmds_serializer port map (
        bit_clock => bit_clock,
        tmds_word => green_tmds_word,
        differential_output => differential_output(3 downto 2)
    );
    blue_tmds_serializer: tmds_serializer port map (
        bit_clock => bit_clock,
        tmds_word => blue_tmds_word,
        differential_output => differential_output(1 downto 0)
    );

    --! Toggles the TMDS clock every 5 bit clocks, so it rises on the 5th,
    --! 15th, 25th, ... edge
    clock_divider: process(bit_clock)
        variable index: integer range 0 to 4 := 0;
    begin
        if rising_edge(bit_clock) then
            if index = 4 then
                tmds_clock <= not tmds_clock;
                index := 0;
            else
                index := index + 1;
            end if;
        end if;
    end process clock_divider;
end rtl;
