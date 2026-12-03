--! @file dvi_controller.vhdl
--! @brief Sends 24-bit pixels as DVI over three TMDS channels and a TMDS
--! clock
--! @details Wires a @ref video_timing generator to three
--! @ref tmds_encoder "encoders", blue on channel 0, green on 1 and red on 2,
--! and a @ref tmds_serializer that shifts characters out with the TMDS clock.
--! See @ref Video.
--!
--! During blanking, the encoders send control characters: channel 0 carries
--! HSYNC (C0) and VSYNC (C1), and channels 1 and 2 send C0 = C1 = 0.
--!
--! `x` and `y` say which pixel to send next: drive `video_data` with its
--! colour during the same pixel clock cycle, and the controller samples it on
--! the next rising edge, along with the sync levels and data enable for that
--! position. Pixels outside the visible area aren't sent, so their color
--! doesn't matter.

library ieee;
use ieee.std_logic_1164.all;

entity dvi_controller is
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
        positive_sync: boolean := false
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
        --! Two bits per lane per shift clock: lane `n` in bits `2n + 1` and
        --! `2n`, bit `2n` first. Lanes 0-2 are TMDS channels 0-2 (blue,
        --! green, red), and lane 3 is the TMDS clock.
        lane_bits: out std_ulogic_vector(7 downto 0)
    );
end dvi_controller;

architecture rtl of dvi_controller is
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

    component tmds_serializer
    port (
        pixel_clock: in std_ulogic;
        shift_clock: in std_ulogic;
        characters: in std_ulogic_vector(29 downto 0);
        lane_bits: out std_ulogic_vector(7 downto 0)
    );
    end component;

    for timing: video_timing use entity work.video_timing;
    for blue_tmds_encoder: tmds_encoder use entity work.tmds_encoder;
    for green_tmds_encoder: tmds_encoder use entity work.tmds_encoder;
    for red_tmds_encoder: tmds_encoder use entity work.tmds_encoder;
    for serializer: tmds_serializer use entity work.tmds_serializer;

    signal hsync: std_ulogic;
    signal vsync: std_ulogic;
    signal data_enable: std_ulogic;
    --! Channel 0's control bits: C1 is VSYNC and C0 is HSYNC
    signal sync_control: std_ulogic_vector(1 downto 0);
    --! The encoders' characters: channel 0 in bits 9-0, 1 in 19-10, 2 in
    --! 29-20
    signal characters: std_ulogic_vector(29 downto 0);
begin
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
            x => x,
            y => y,
            hsync => hsync,
            vsync => vsync,
            data_enable => data_enable
        );

    sync_control <= vsync & hsync;

    blue_tmds_encoder: tmds_encoder port map (
        tmds_clock => pixel_clock,
        video_data => video_data(7 downto 0),
        control_data => sync_control,
        video_data_enable => data_enable,
        output_signal => characters(9 downto 0)
    );
    green_tmds_encoder: tmds_encoder port map (
        tmds_clock => pixel_clock,
        video_data => video_data(15 downto 8),
        control_data => "00",
        video_data_enable => data_enable,
        output_signal => characters(19 downto 10)
    );
    red_tmds_encoder: tmds_encoder port map (
        tmds_clock => pixel_clock,
        video_data => video_data(23 downto 16),
        control_data => "00",
        video_data_enable => data_enable,
        output_signal => characters(29 downto 20)
    );

    serializer: tmds_serializer port map (
        pixel_clock => pixel_clock,
        shift_clock => shift_clock,
        characters => characters,
        lane_bits => lane_bits
    );
end rtl;
