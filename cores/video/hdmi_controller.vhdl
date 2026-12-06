--! @file hdmi_controller.vhdl
--! @brief Sends 24-bit pixels and stereo audio as HDMI over three TMDS
--! channels and a TMDS clock
--! @details The @ref dvi_controller's video, plus what HDMI adds to it
--! (section 5.2 of the HDMI 1.4 specification): each data period is
--! announced by a Preamble and starts with a Guard Band, and the blanking
--! carries Data Islands of packets, which carry the audio and describe the
--! video and audio streams. See @ref Video.
--!
--! **Line layout.** Every line's horizontal blanking, visible or not, has
--! the same layout, counting from the first pixel after the visible ones
--! (`x` = `h_active`):
--!
--! | Pixels | Period | Channel 0 | Channels 1 and 2 |
--! |---|---|---|---|
--! | 0-3 | Control | HSYNC, VSYNC | CTL0-CTL3 = 0 |
--! | 4-11 | Data Island Preamble | HSYNC, VSYNC | CTL0-CTL3 = 1, 0, 1, 0 |
--! | 12-13 | Data Island Leading Guard Band | TERC4 `11`, VSYNC, HSYNC | `0100110011` |
--! | 14-77 | Two packets, 32 characters each | TERC4: bit 3, header, VSYNC, HSYNC | TERC4: subpacket bits |
--! | 78-79 | Data Island Trailing Guard Band | As the leading one | As the leading one |
--! | 80 on | Control | HSYNC, VSYNC | CTL0-CTL3 = 0 |
--!
--! Channel 0's bit 3 is 0 in the island's first packet character and 1 in
--! the rest. The control period before each island is 12 characters, the
--! spec's minimum, including the preamble. When the next line is visible,
--! its last 10 pixels are the Video Preamble (CTL0-CTL3 = 1, 0, 0, 0) and
--! the Video Leading Guard Band (TERC4 `1000` on channels 0 and 2,
--! `0100110011` on channel 1). The blanking must be long enough for all of
--! that and 4 control characters between the island and the Video
--! Preamble: 94 pixels, which 640x480's 160 is. Every frame's vertical
--! blanking has control periods far longer than the Extended Control
--! Period the spec requires every 50 ms (32 characters).
--!
--! **Packets.** The @ref packet_scheduler chooses each packet, the
--! @ref packet_assembler spreads it over its 32 characters with its BCH
--! parity, and a @ref terc4_encoder per channel encodes the characters.
--! The InfoFrames are due when the vertical blanking starts.
--!
--! **Audio.** `audio_left` and `audio_right` are levels on `audio_clock`,
--! its own clock, which can be any frequency. The @ref audio_sampler brings
--! them into the pixel clock domain and makes samples of them at
--! `audio_sample_rate`, each the average of the level over a sample period.
--! Their timing comes from the pixel clock (`pixel_clock_frequency` must be
--! its real frequency), so the Audio Clock Regeneration packets' CTS is
--! exact: `pixel_clock_frequency` N / (128 `audio_sample_rate`), which must
--! be a whole number. For 48 kHz and N = 6144 from 25 MHz, it's 25000.
--!
--! **Characters.** Each channel has a @ref tmds_encoder (video and control
--! characters) and a @ref terc4_encoder (Data Island and guard band
--! characters), which register their characters on the same pixel clock
--! edge, along with which one the channel sends. Channels 1 and 2's guard
--! band character `0100110011` isn't a TERC4 character, so it's a
--! constant. The @ref tmds_serializer reads the result 2 to 3 shift clocks
--! after the edge, when it's settled.
--!
--! `x` and `y`, `video_data` and the pipeline are as for the
--! @ref dvi_controller.

library ieee;
use ieee.std_logic_1164.all;

entity hdmi_controller is
    generic (
        --! See @ref video_timing for the timing generics. The defaults are
        --! 640x480p.
        h_active: positive := 640;
        h_front_porch: natural := 16;
        h_sync: positive := 96;
        h_back_porch: natural := 48;
        v_active: positive := 480;
        v_front_porch: natural := 10;
        v_sync: positive := 2;
        v_back_porch: natural := 33;
        positive_sync: boolean := false;
        --! The pixel clock's frequency, in Hz
        pixel_clock_frequency: positive := 25_000_000;
        --! The audio sample rate, in Hz
        audio_sample_rate: positive := 48_000;
        --! Audio Clock Regeneration's N: 6144 for 48 kHz, 6272 for 44.1
        --! kHz, 4096 for 32 kHz
        audio_clock_n: positive := 6144;
        --! The video format's Video Identification Code (CEA-861), for the
        --! AVI InfoFrame: 1 is 640x480p
        video_id_code: natural range 0 to 127 := 1;
        --! The picture's aspect ratio is 16:9, not 4:3
        wide_aspect: boolean := false
    );
    port (
        --! The pixel clock, one cycle per character
        pixel_clock: in std_ulogic;
        --! Five times the pixel clock, from the same PLL
        shift_clock: in std_ulogic;
        --! The colour of the pixel at (`x`, `y`): red in bits 23-16, green in
        --! 15-8, blue in 7-0
        video_data: in std_ulogic_vector(23 downto 0);
        --! The horizontal position of the next pixel to send, from the first
        --! visible pixel of the line. Values past `h_active` - 1 are in
        --! horizontal blanking.
        x: out natural range 0 to h_active + h_front_porch + h_sync + h_back_porch - 1;
        --! The line of the next pixel to send, from the first visible line.
        --! Values past `v_active` - 1 are in vertical blanking.
        y: out natural range 0 to v_active + v_front_porch + v_sync + v_back_porch - 1;
        --! The audio levels' clock
        audio_clock: in std_ulogic;
        --! The left channel's level, two's complement, on `audio_clock`
        audio_left: in std_ulogic_vector(15 downto 0);
        --! The right channel's level, two's complement, on `audio_clock`
        audio_right: in std_ulogic_vector(15 downto 0);
        --! Two bits per lane per shift clock: lane `n` in bits `2n + 1` and
        --! `2n`, bit `2n` first. Lanes 0-2 are TMDS channels 0-2 (blue,
        --! green, red), and lane 3 is the TMDS clock.
        lane_bits: out std_ulogic_vector(7 downto 0)
    );
end hdmi_controller;

architecture rtl of hdmi_controller is
    component video_timing
    generic (
        h_active: positive;
        h_front_porch: natural;
        h_sync: positive;
        h_back_porch: natural;
        v_active: positive;
        v_front_porch: natural;
        v_sync: positive;
        v_back_porch: natural;
        positive_sync: boolean
    );
    port (
        pixel_clock: in std_ulogic;
        x: out natural range 0 to h_active + h_front_porch + h_sync + h_back_porch - 1;
        y: out natural range 0 to v_active + v_front_porch + v_sync + v_back_porch - 1;
        hsync: out std_ulogic;
        vsync: out std_ulogic;
        data_enable: out std_ulogic
    );
    end component;

    component tmds_encoder
    port (
        tmds_clock: in std_ulogic;
        video_data: in std_ulogic_vector(7 downto 0);
        control_data: in std_ulogic_vector(1 downto 0);
        video_data_enable: in std_ulogic;
        output_signal: out std_ulogic_vector(9 downto 0)
    );
    end component;

    component terc4_encoder
    port (
        tmds_clock: in std_ulogic;
        data: in std_ulogic_vector(3 downto 0);
        output_signal: out std_ulogic_vector(9 downto 0)
    );
    end component;

    component tmds_serializer
    port (
        pixel_clock: in std_ulogic;
        shift_clock: in std_ulogic;
        characters: in std_ulogic_vector(29 downto 0);
        lane_bits: out std_ulogic_vector(7 downto 0)
    );
    end component;

    component audio_sampler
    generic (
        pixel_clock_frequency: positive;
        audio_sample_rate: positive
    );
    port (
        audio_clock: in std_ulogic;
        audio_left: in std_ulogic_vector(15 downto 0);
        audio_right: in std_ulogic_vector(15 downto 0);
        pixel_clock: in std_ulogic;
        sample_valid: out std_ulogic;
        sample_left: out std_ulogic_vector(15 downto 0);
        sample_right: out std_ulogic_vector(15 downto 0)
    );
    end component;

    component packet_scheduler
    generic (
        audio_sample_rate: positive;
        audio_clock_n: positive;
        audio_clock_cts: positive;
        video_id_code: natural range 0 to 127;
        wide_aspect: boolean
    );
    port (
        pixel_clock: in std_ulogic;
        sample_valid: in std_ulogic;
        sample_left: in std_ulogic_vector(15 downto 0);
        sample_right: in std_ulogic_vector(15 downto 0);
        frame_start: in std_ulogic;
        packet_load: in std_ulogic;
        header: out std_ulogic_vector(23 downto 0);
        subpackets: out std_ulogic_vector(223 downto 0)
    );
    end component;

    component packet_assembler
    port (
        pixel_clock: in std_ulogic;
        in_packet: in std_ulogic;
        packet_character: in natural range 0 to 31;
        header: in std_ulogic_vector(23 downto 0);
        subpackets: in std_ulogic_vector(223 downto 0);
        header_bit: out std_ulogic;
        channel_1: out std_ulogic_vector(3 downto 0);
        channel_2: out std_ulogic_vector(3 downto 0)
    );
    end component;

    for timing: video_timing use entity work.video_timing;
    for blue_tmds_encoder: tmds_encoder use entity work.tmds_encoder;
    for green_tmds_encoder: tmds_encoder use entity work.tmds_encoder;
    for red_tmds_encoder: tmds_encoder use entity work.tmds_encoder;
    for blue_terc4_encoder: terc4_encoder use entity work.terc4_encoder;
    for green_terc4_encoder: terc4_encoder use entity work.terc4_encoder;
    for red_terc4_encoder: terc4_encoder use entity work.terc4_encoder;
    for serializer: tmds_serializer use entity work.tmds_serializer;
    for sampler: audio_sampler use entity work.audio_sampler;
    for scheduler: packet_scheduler use entity work.packet_scheduler;
    for assembler: packet_assembler use entity work.packet_assembler;

    constant H_TOTAL: positive := h_active + h_front_porch + h_sync + h_back_porch;
    constant V_TOTAL: positive := v_active + v_front_porch + v_sync + v_back_porch;

    -- #region Line layout
    --! The packets in each Data Island
    constant ISLAND_PACKETS: positive := 2;
    --! The Data Island Preamble, after 4 control characters
    constant ISLAND_PREAMBLE_START: natural := h_active + 4;
    --! The Data Island's Leading Guard Band
    constant ISLAND_START: natural := ISLAND_PREAMBLE_START + 8;
    --! The first packet
    constant PACKETS_START: natural := ISLAND_START + 2;
    --! The Trailing Guard Band
    constant PACKETS_END: natural := PACKETS_START + 32 * ISLAND_PACKETS;
    --! The control period after the island
    constant ISLAND_END: natural := PACKETS_END + 2;
    --! The Video Preamble and the Video Leading Guard Band
    constant VIDEO_PREAMBLE_START: natural := H_TOTAL - 10;
    constant VIDEO_GUARD_START: natural := H_TOTAL - 2;
    -- #endregion

    --! CTS for the Audio Clock Regeneration packets: the pixel clocks in
    --! N / 128 sample periods. In reals, since the product overflows an
    --! integer.
    constant AUDIO_CLOCK_CTS: positive := integer(
        real(pixel_clock_frequency) * real(audio_clock_n) / (128.0 * real(audio_sample_rate)));

    --! The character a channel sends: the TMDS encoder's, the TERC4
    --! encoder's, or the guard band constant
    constant GUARD_BAND: std_ulogic_vector(9 downto 0) := "0100110011";

    signal x_count: natural range 0 to H_TOTAL - 1;
    signal y_count: natural range 0 to V_TOTAL - 1;
    signal hsync: std_ulogic;
    signal vsync: std_ulogic;
    signal data_enable: std_ulogic;

    -- #region The pixel's period
    signal video_preamble: std_ulogic;
    signal video_guard: std_ulogic;
    signal island_preamble: std_ulogic;
    signal island_guard: std_ulogic;
    signal in_packet: std_ulogic;
    --! Which character of its packet the pixel is
    signal packet_character: natural range 0 to 31;
    --! The next pixel starts a packet
    signal packet_load: std_ulogic;
    --! The vertical blanking starts
    signal frame_start: std_ulogic;
    -- #endregion

    -- #region Packets
    signal sample_valid: std_ulogic;
    signal sample_left: std_ulogic_vector(15 downto 0);
    signal sample_right: std_ulogic_vector(15 downto 0);
    signal header: std_ulogic_vector(23 downto 0);
    signal subpackets: std_ulogic_vector(223 downto 0);
    signal header_bit: std_ulogic;
    signal packet_channel_1: std_ulogic_vector(3 downto 0);
    signal packet_channel_2: std_ulogic_vector(3 downto 0);
    -- #endregion

    -- #region Channels
    --! Each channel's control bits (C1, C0): HSYNC and VSYNC on channel 0,
    --! CTL0-CTL1 on 1 and CTL2-CTL3 on 2
    signal sync_control: std_ulogic_vector(1 downto 0);
    signal control_1: std_ulogic_vector(1 downto 0);
    signal control_2: std_ulogic_vector(1 downto 0);
    --! Each channel's TERC4 word
    signal terc4_0: std_ulogic_vector(3 downto 0);
    signal terc4_1: std_ulogic_vector(3 downto 0);
    signal terc4_2: std_ulogic_vector(3 downto 0);
    --! Each channel sends its TERC4 encoder's character (bit `n` for
    --! channel `n`), or the guard band constant, instead of its TMDS
    --! encoder's, registered with the encoders
    signal send_terc4: std_ulogic_vector(2 downto 0) := (others => '0');
    signal send_guard: std_ulogic_vector(2 downto 0) := (others => '0');
    --! The encoders' characters: channel `n` in bits `10n + 9` to `10n`
    signal tmds_characters: std_ulogic_vector(29 downto 0);
    signal terc4_characters: std_ulogic_vector(29 downto 0);
    signal characters: std_ulogic_vector(29 downto 0);
    -- #endregion
begin
    assert VIDEO_PREAMBLE_START >= ISLAND_END + 4
        report "The horizontal blanking is too short for a Data Island" severity failure;
    assert real(AUDIO_CLOCK_CTS) * 128.0 * real(audio_sample_rate) = real(pixel_clock_frequency) * real(audio_clock_n)
        report "CTS isn't a whole number" severity failure;

    timing: video_timing
        generic map (
            h_active => h_active,
            h_front_porch => h_front_porch,
            h_sync => h_sync,
            h_back_porch => h_back_porch,
            v_active => v_active,
            v_front_porch => v_front_porch,
            v_sync => v_sync,
            v_back_porch => v_back_porch,
            positive_sync => positive_sync
        )
        port map (
            pixel_clock => pixel_clock,
            x => x_count,
            y => y_count,
            hsync => hsync,
            vsync => vsync,
            data_enable => data_enable
        );
    x <= x_count;
    y <= y_count;

    periods: process(x_count, y_count)
        variable next_line_visible: boolean;
    begin
        if y_count = V_TOTAL - 1 then
            next_line_visible := true;
        else
            next_line_visible := y_count + 1 < v_active;
        end if;

        video_preamble <= '0';
        video_guard <= '0';
        if next_line_visible and x_count >= VIDEO_PREAMBLE_START then
            if x_count >= VIDEO_GUARD_START then
                video_guard <= '1';
            else
                video_preamble <= '1';
            end if;
        end if;

        island_preamble <= '0';
        island_guard <= '0';
        in_packet <= '0';
        if x_count >= ISLAND_PREAMBLE_START and x_count < ISLAND_START then
            island_preamble <= '1';
        elsif (x_count >= ISLAND_START and x_count < PACKETS_START)
            or (x_count >= PACKETS_END and x_count < ISLAND_END)
        then
            island_guard <= '1';
        elsif x_count >= PACKETS_START and x_count < PACKETS_END then
            in_packet <= '1';
        end if;

        if x_count >= PACKETS_START and x_count < PACKETS_END then
            packet_character <= (x_count - PACKETS_START) mod 32;
        else
            packet_character <= 0;
        end if;

        packet_load <= '0';
        if x_count + 1 >= PACKETS_START and x_count + 1 < PACKETS_END
            and (x_count + 1 - PACKETS_START) mod 32 = 0
        then
            packet_load <= '1';
        end if;

        if x_count = 0 and y_count = v_active then
            frame_start <= '1';
        else
            frame_start <= '0';
        end if;
    end process periods;

    -- #region Audio and packets
    sampler: audio_sampler
        generic map (
            pixel_clock_frequency => pixel_clock_frequency,
            audio_sample_rate => audio_sample_rate
        )
        port map (
            audio_clock => audio_clock,
            audio_left => audio_left,
            audio_right => audio_right,
            pixel_clock => pixel_clock,
            sample_valid => sample_valid,
            sample_left => sample_left,
            sample_right => sample_right
        );

    scheduler: packet_scheduler
        generic map (
            audio_sample_rate => audio_sample_rate,
            audio_clock_n => audio_clock_n,
            audio_clock_cts => AUDIO_CLOCK_CTS,
            video_id_code => video_id_code,
            wide_aspect => wide_aspect
        )
        port map (
            pixel_clock => pixel_clock,
            sample_valid => sample_valid,
            sample_left => sample_left,
            sample_right => sample_right,
            frame_start => frame_start,
            packet_load => packet_load,
            header => header,
            subpackets => subpackets
        );

    assembler: packet_assembler
        port map (
            pixel_clock => pixel_clock,
            in_packet => in_packet,
            packet_character => packet_character,
            header => header,
            subpackets => subpackets,
            header_bit => header_bit,
            channel_1 => packet_channel_1,
            channel_2 => packet_channel_2
        );
    -- #endregion

    -- #region Channels
    sync_control <= vsync & hsync;
    control_1 <= "01" when video_preamble = '1' or island_preamble = '1' else "00";
    control_2 <= "01" when island_preamble = '1' else "00";

    words: process(video_guard, island_guard, x_count, header_bit, vsync, hsync,
                   packet_channel_1, packet_channel_2)
        variable first_character: std_ulogic;
    begin
        if video_guard = '1' then
            terc4_0 <= "1000";
        elsif island_guard = '1' then
            terc4_0 <= "11" & vsync & hsync;
        else
            -- Bit 3 is clear only for the island's first packet character
            if x_count = PACKETS_START then
                first_character := '0';
            else
                first_character := '1';
            end if;
            terc4_0 <= first_character & header_bit & vsync & hsync;
        end if;
        terc4_1 <= packet_channel_1;
        if video_guard = '1' then
            terc4_2 <= "1000";
        else
            terc4_2 <= packet_channel_2;
        end if;
    end process words;

    choose: process(pixel_clock)
    begin
        if rising_edge(pixel_clock) then
            send_terc4(0) <= video_guard or island_guard or in_packet;
            send_guard(0) <= '0';
            send_terc4(1) <= in_packet;
            send_guard(1) <= video_guard or island_guard;
            send_terc4(2) <= video_guard or in_packet;
            send_guard(2) <= island_guard;
        end if;
    end process choose;

    blue_tmds_encoder: tmds_encoder port map (
        tmds_clock => pixel_clock,
        video_data => video_data(7 downto 0),
        control_data => sync_control,
        video_data_enable => data_enable,
        output_signal => tmds_characters(9 downto 0)
    );
    green_tmds_encoder: tmds_encoder port map (
        tmds_clock => pixel_clock,
        video_data => video_data(15 downto 8),
        control_data => control_1,
        video_data_enable => data_enable,
        output_signal => tmds_characters(19 downto 10)
    );
    red_tmds_encoder: tmds_encoder port map (
        tmds_clock => pixel_clock,
        video_data => video_data(23 downto 16),
        control_data => control_2,
        video_data_enable => data_enable,
        output_signal => tmds_characters(29 downto 20)
    );

    blue_terc4_encoder: terc4_encoder port map (
        tmds_clock => pixel_clock,
        data => terc4_0,
        output_signal => terc4_characters(9 downto 0)
    );
    green_terc4_encoder: terc4_encoder port map (
        tmds_clock => pixel_clock,
        data => terc4_1,
        output_signal => terc4_characters(19 downto 10)
    );
    red_terc4_encoder: terc4_encoder port map (
        tmds_clock => pixel_clock,
        data => terc4_2,
        output_signal => terc4_characters(29 downto 20)
    );

    select_characters: process(send_terc4, send_guard, tmds_characters, terc4_characters)
    begin
        for n in 0 to 2 loop
            if send_guard(n) = '1' then
                characters(10 * n + 9 downto 10 * n) <= GUARD_BAND;
            elsif send_terc4(n) = '1' then
                characters(10 * n + 9 downto 10 * n) <= terc4_characters(10 * n + 9 downto 10 * n);
            else
                characters(10 * n + 9 downto 10 * n) <= tmds_characters(10 * n + 9 downto 10 * n);
            end if;
        end loop;
    end process select_characters;

    serializer: tmds_serializer port map (
        pixel_clock => pixel_clock,
        shift_clock => shift_clock,
        characters => characters,
        lane_bits => lane_bits
    );
    -- #endregion
end rtl;
