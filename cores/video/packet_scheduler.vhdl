--! @file packet_scheduler.vhdl
--! @brief Chooses and builds the HDMI packets for each Data Island: audio
--! samples, Audio Clock Regeneration, and the AVI and Audio InfoFrames
--! @details The @ref hdmi_controller has a slot for a packet every so
--! often (two in every line's horizontal blanking), and raises
--! `packet_load` in the pixel clock cycle before each one starts. On that
--! cycle's edge, this entity puts the slot's packet on `header` and
--! `subpackets`, and holds it there for the 32 characters the
--! @ref packet_assembler takes to send it. Each slot gets the first of
--! these that's waiting (sections 5.3 and 7 of the HDMI 1.4
--! specification):
--!
--! 1. **Audio Sample.** The @ref audio_sampler's samples wait in a FIFO, and
--!    the spec requires an Audio Sample packet whenever one is waiting
--!    (7.8.1). It takes up to four (layout 0: two channels, one sample per
--!    subpacket). Each subpacket is an IEC 60958 frame: the left and right
--!    16-bit samples (as the top 16 bits of 24), and each sub-frame's
--!    validity (0, valid), user data (0), channel status and even parity
--!    bits. The channel status bits are the 192 of a consumer block (see
--!    `CHANNEL_STATUS`), one per frame, and `B.X` marks the subpacket that
--!    starts a block.
--! 2. **Audio Clock Regeneration.** The sink rebuilds the audio clock from
--!    the TMDS clock: `128 fs = f_TMDS N / CTS` (section 7.2). N is
--!    `audio_clock_n` (6144 is the spec's value for 48 kHz), and CTS is the
--!    number of TMDS clocks in N / 128 sample periods, which the
--!    @ref hdmi_controller works out from the generics, since the samples
--!    are timed by the pixel clock. A packet is due every N / 128 samples
--!    (7.8.2), once a millisecond at 48 kHz.
--! 3. **AVI InfoFrame**, then **Audio InfoFrame.** Each is due once a frame
--!    (`frame_start`), more often than the spec's once every two (8.2.1 and
--!    8.2.2). The AVI InfoFrame describes RGB video with the default
--!    quantization range (full range for 640x480), the VIC
--!    (`video_id_code`) and its picture aspect ratio (`wide_aspect`). The
--!    Audio InfoFrame describes two channels of L-PCM, front left and right,
--!    leaving everything else to the stream (HDMI requires that for L-PCM).
--! 4. **Null**, all zeros, if nothing else is waiting.
--!
--! The FIFO holds 8 samples. At 48 kHz with two slots a line at 640x480,
--! no more than 2 are ever waiting.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity packet_scheduler is
    generic (
        --! The audio sample rate, in Hz, for the channel status bits
        audio_sample_rate: positive := 48_000;
        --! Audio Clock Regeneration's N
        audio_clock_n: positive := 6144;
        --! Audio Clock Regeneration's CTS
        audio_clock_cts: positive := 25_000;
        --! The video format's Video Identification Code (CEA-861), for the
        --! AVI InfoFrame: 1 is 640x480p
        video_id_code: natural range 0 to 127 := 1;
        --! The picture's aspect ratio is 16:9, not 4:3
        wide_aspect: boolean := false
    );
    port (
        --! The pixel clock
        pixel_clock: in std_ulogic;
        --! A new sample, from the @ref audio_sampler
        sample_valid: in std_ulogic;
        --! The left channel's sample, two's complement
        sample_left: in std_ulogic_vector(15 downto 0);
        --! The right channel's sample, two's complement
        sample_right: in std_ulogic_vector(15 downto 0);
        --! A new frame: the InfoFrames are due again
        frame_start: in std_ulogic;
        --! A packet slot starts on the next pixel clock: put its packet out
        --! on this edge
        packet_load: in std_ulogic;
        --! The packet header: HB0 in bits 7-0, HB1 in 15-8 and HB2 in
        --! 23-16
        header: out std_ulogic_vector(23 downto 0) := (others => '0');
        --! The subpackets: subpacket `k` in bits `56k + 55` to `56k`, SB0 in
        --! its lowest byte
        subpackets: out std_ulogic_vector(223 downto 0) := (others => '0')
    );
end packet_scheduler;

architecture rtl of packet_scheduler is
    -- #region Packets
    --! A whole packet: the subpackets in bits 247-24, and the header in
    --! 23-0
    subtype packet_t is std_ulogic_vector(247 downto 0);
    type bytes_t is array(natural range <>) of natural range 0 to 255;

    --! A packet from its header bytes and its packet bytes (PB0-PB27,
    --! subpacket 0's SB0-SB6 first)
    function packet(header_bytes: bytes_t; body_bytes: bytes_t) return packet_t is
        variable result: packet_t := (others => '0');
    begin
        for i in 0 to 2 loop
            result(8 * i + 7 downto 8 * i) := std_ulogic_vector(to_unsigned(header_bytes(i), 8));
        end loop;
        for i in body_bytes'range loop
            result(24 + 8 * i + 7 downto 24 + 8 * i) := std_ulogic_vector(to_unsigned(body_bytes(i), 8));
        end loop;
        return result;
    end function;

    --! An InfoFrame packet (section 5.3.5) of CEA-861 data bytes 1 to n,
    --! with its checksum in PB0: the header, the data bytes and the
    --! checksum add up to 0
    function infoframe(frame_type: natural; version: natural; data: bytes_t) return packet_t is
        variable body_bytes: bytes_t(0 to 27) := (others => 0);
        variable sum: natural := 0;
    begin
        sum := 16#80# + frame_type + version + data'length;
        for i in data'range loop
            body_bytes(1 + i - data'low) := data(i);
            sum := sum + data(i);
        end loop;
        body_bytes(0) := (256 - sum mod 256) mod 256;
        return packet((16#80# + frame_type, version, data'length), body_bytes);
    end function;

    --! M, the picture's aspect ratio: 4:3 (1) or 16:9 (2)
    function picture_aspect(wide: boolean) return natural is
    begin
        if wide then
            return 2;
        end if;
        return 1;
    end function;

    --! The AVI InfoFrame, version 2 (Table 8-2): RGB (Y = 0), no active
    --! format (A0 = 0, R = 8, the same as the picture), no bars, scan,
    --! colorimetry or content type, the default quantization range (Q =
    --! 0), the VIC and no pixel repetition
    constant AVI_INFOFRAME: packet_t := infoframe(16#02#, 2, (
        0,
        picture_aspect(wide_aspect) * 16 + 8,
        0,
        video_id_code,
        0, 0, 0, 0, 0, 0, 0, 0, 0
    ));

    --! The Audio InfoFrame, version 1 (Table 8-8): two channels (CC = 1),
    --! coding type, sample size and sample frequency from the stream (0),
    --! and front left and right (CA = 0)
    constant AUDIO_INFOFRAME: packet_t := infoframe(16#04#, 1, (1, 0, 0, 0, 0, 0, 0, 0, 0, 0));

    --! The Audio Clock Regeneration packet (Tables 5-10 and 5-11): four
    --! copies of the subpacket with CTS and N, 20 bits each
    function clock_regeneration_packet(cts: natural; n: natural) return packet_t is
        variable body_bytes: bytes_t(0 to 27);
    begin
        for k in 0 to 3 loop
            body_bytes(7 * k to 7 * k + 6) := (
                0,
                (cts / 65536) mod 16, (cts / 256) mod 256, cts mod 256,
                (n / 65536) mod 16, (n / 256) mod 256, n mod 256
            );
        end loop;
        return packet((16#01#, 0, 0), body_bytes);
    end function;
    constant CLOCK_REGENERATION: packet_t := clock_regeneration_packet(audio_clock_cts, audio_clock_n);

    --! The IEC 60958-3 channel status block for consumer 16-bit, 2-channel
    --! L-PCM, bit 0 first: consumer use, linear PCM, no copyright asserted
    --! (bit 2), no emphasis, mode 0, general category, no source or channel
    --! number, the sampling frequency (bits 24-27), clock accuracy level
    --! II, and a 16-bit word of at most 20 (bits 32-35: 0, 1, 0, 0)
    function channel_status_block(sample_rate: positive) return std_ulogic_vector is
        variable status: std_ulogic_vector(191 downto 0) := (others => '0');
        variable frequency: natural;
    begin
        case sample_rate is
            when 44_100 => frequency := 2#0000#;
            when 48_000 => frequency := 2#0010#;
            when 32_000 => frequency := 2#0011#;
            when 88_200 => frequency := 2#1000#;
            when 96_000 => frequency := 2#1010#;
            when 176_400 => frequency := 2#1100#;
            when 192_000 => frequency := 2#1110#;
            -- Not indicated
            when others => frequency := 2#0001#;
        end case;
        status(2) := '1';
        status(27 downto 24) := std_ulogic_vector(to_unsigned(frequency, 4));
        status(33) := '1';
        return status;
    end function;
    constant CHANNEL_STATUS: std_ulogic_vector(191 downto 0) := channel_status_block(audio_sample_rate);
    --! IEC 60958's frames per channel status block
    constant BLOCK_FRAMES: positive := 192;

    --! The ones in a sample, odd (1) or even (0)
    function parity(sample: std_ulogic_vector) return std_ulogic is
        variable result: std_ulogic := '0';
    begin
        for i in sample'range loop
            result := result xor sample(i);
        end loop;
        return result;
    end function;
    -- #endregion

    -- #region Audio samples
    constant FIFO_DEPTH: positive := 8;
    --! Each waiting sample: the right channel in bits 31-16 and the left in
    --! 15-0
    type samples_t is array(0 to FIFO_DEPTH - 1) of std_ulogic_vector(31 downto 0);
    signal fifo: samples_t := (others => (others => '0'));
    signal read_pointer: unsigned(2 downto 0) := (others => '0');
    signal write_pointer: unsigned(2 downto 0) := (others => '0');
    --! How many samples are waiting
    signal stored: natural range 0 to FIFO_DEPTH := 0;
    --! The IEC 60958 frame number of the next sample sent, in its channel
    --! status block
    signal frame: natural range 0 to BLOCK_FRAMES - 1 := 0;
    -- #endregion

    --! Counts 128 per sample, wrapping at N when a regeneration packet is
    --! due
    signal regeneration_phase: natural range 0 to audio_clock_n - 1 := 0;
    signal regeneration_due: std_ulogic := '0';
    signal avi_infoframe_due: std_ulogic := '0';
    signal audio_infoframe_due: std_ulogic := '0';
begin
    assert audio_clock_n >= 128 report "N must be at least 128" severity failure;

    schedule: process(pixel_clock)
        variable taken: natural range 0 to 4;
        variable next_packet: packet_t;
        variable entry: std_ulogic_vector(31 downto 0);
        variable sample_frame: natural range 0 to BLOCK_FRAMES - 1;
        variable status_bit: std_ulogic;
        variable present: std_ulogic_vector(3 downto 0);
        variable block_start: std_ulogic_vector(3 downto 0);
    begin
        if rising_edge(pixel_clock) then
            taken := 0;
            if packet_load = '1' then
                if stored > 0 then
                    if stored > 4 then
                        taken := 4;
                    else
                        taken := stored;
                    end if;
                    next_packet := (others => '0');
                    present := (others => '0');
                    block_start := (others => '0');
                    for k in 0 to 3 loop
                        if k < taken then
                            entry := fifo(to_integer(read_pointer + k));
                            sample_frame := (frame + k) mod BLOCK_FRAMES;
                            status_bit := CHANNEL_STATUS(sample_frame);
                            present(k) := '1';
                            if sample_frame = 0 then
                                block_start(k) := '1';
                            end if;
                            -- SB0-SB2: the left sample in time slots 12-27
                            -- (L.4-L.11 are 0), SB3-SB5: the right, SB6: P,
                            -- C, U and V for the right then the left
                            next_packet(24 + 56 * k + 23 downto 24 + 56 * k) := entry(15 downto 0) & x"00";
                            next_packet(24 + 56 * k + 47 downto 24 + 56 * k + 24) := entry(31 downto 16) & x"00";
                            next_packet(24 + 56 * k + 55 downto 24 + 56 * k + 48) :=
                                (parity(entry(31 downto 16)) xor status_bit) & status_bit & "00" &
                                (parity(entry(15 downto 0)) xor status_bit) & status_bit & "00";
                        end if;
                    end loop;
                    -- HB0: Audio Sample, HB1: layout 0 and sample_present,
                    -- HB2: B and sample_flat (none)
                    next_packet(23 downto 0) := block_start & "0000" & "0000" & present & x"02";
                    frame <= (frame + taken) mod BLOCK_FRAMES;
                elsif regeneration_due = '1' then
                    next_packet := CLOCK_REGENERATION;
                    regeneration_due <= '0';
                elsif avi_infoframe_due = '1' then
                    next_packet := AVI_INFOFRAME;
                    avi_infoframe_due <= '0';
                elsif audio_infoframe_due = '1' then
                    next_packet := AUDIO_INFOFRAME;
                    audio_infoframe_due <= '0';
                else
                    next_packet := (others => '0');
                end if;
                header <= next_packet(23 downto 0);
                subpackets <= next_packet(247 downto 24);
            end if;

            -- A sample arriving with the FIFO full is lost, which the slots
            -- are frequent enough to never let happen
            if sample_valid = '1' and stored - taken < FIFO_DEPTH then
                fifo(to_integer(write_pointer)) <= sample_right & sample_left;
                write_pointer <= write_pointer + 1;
                stored <= stored - taken + 1;
            else
                stored <= stored - taken;
            end if;
            read_pointer <= read_pointer + taken;

            if sample_valid = '1' then
                if regeneration_phase >= audio_clock_n - 128 then
                    regeneration_phase <= regeneration_phase + 128 - audio_clock_n;
                    regeneration_due <= '1';
                else
                    regeneration_phase <= regeneration_phase + 128;
                end if;
            end if;

            if frame_start = '1' then
                avi_infoframe_due <= '1';
                audio_infoframe_due <= '1';
            end if;
        end if;
    end process schedule;
end rtl;
