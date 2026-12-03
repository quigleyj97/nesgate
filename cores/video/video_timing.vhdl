--! @file video_timing.vhdl
--! @brief Counts out a video frame: the pixel position, the sync pulses and
--! the data enable
--! @details Counts pixels along each line and lines down the frame, one pixel
--! per pixel clock. Position (0, 0) is the top left visible pixel, so the
--! visible area comes first in each line and each frame, followed by the
--! front porch, the sync pulse and the back porch.
--!
--! The generics default to CEA-861's 640x480p (VIC 1): 800 pixels per line
--! and 525 lines per frame, with both sync pulses active low.
--!
--! Every output is a function of the current position: `x` and `y` are the
--! counters, and `hsync`, `vsync` and `data_enable` are decoded from them, so
--! they all describe the same pixel.
--!
--! - `hsync` is active for `h_sync` pixels, starting `h_front_porch` pixels
--!   after the last visible pixel of the line.
--! - `vsync` is active for `v_sync` lines. As CEA-861 requires for progressive
--!   formats, its edges coincide with HSYNC's leading edge: it starts at the
--!   HSYNC leading edge `v_front_porch` lines after the one that ends the last
--!   visible line.
--! - `data_enable` is high on visible pixels.

library ieee;
use ieee.std_logic_1164.all;

entity video_timing is
    generic (
        --! Visible pixels per line
        h_active: positive := 640;
        --! Pixels between the last visible pixel and HSYNC
        h_front_porch: natural := 16;
        --! The length of HSYNC, in pixels
        h_sync: positive := 96;
        --! Pixels between the end of HSYNC and the next line's first visible
        --! pixel
        h_back_porch: natural := 48;
        --! Visible lines per frame
        v_active: positive := 480;
        --! Lines between the last visible line and VSYNC
        v_front_porch: natural := 10;
        --! The length of VSYNC, in lines
        v_sync: positive := 2;
        --! Lines between the end of VSYNC and the next frame's first visible
        --! line
        v_back_porch: natural := 33;
        --! Whether HSYNC and VSYNC are active high (true) or active low
        positive_sync: boolean := false
    );
    port (
        --! The pixel clock
        pixel_clock: in std_ulogic;
        --! The pixel's horizontal position, from the line's first visible
        --! pixel
        x: out natural range 0 to h_active + h_front_porch + h_sync + h_back_porch - 1 := 0;
        --! The pixel's line, from the frame's first visible line
        y: out natural range 0 to v_active + v_front_porch + v_sync + v_back_porch - 1 := 0;
        --! The horizontal sync level
        hsync: out std_ulogic;
        --! The vertical sync level
        vsync: out std_ulogic;
        --! Whether the pixel is visible
        data_enable: out std_ulogic
    );
end video_timing;

architecture rtl of video_timing is
    constant H_TOTAL: positive := h_active + h_front_porch + h_sync + h_back_porch;
    constant V_TOTAL: positive := v_active + v_front_porch + v_sync + v_back_porch;
    --! Where HSYNC starts in each line
    constant H_SYNC_START: natural := h_active + h_front_porch;
    --! The line VSYNC starts on: the HSYNC leading edge that ends the last
    --! visible line is on line `v_active - 1`
    constant V_SYNC_FIRST: natural := v_active - 1 + v_front_porch;
    --! The line VSYNC ends on
    constant V_SYNC_LAST: natural := V_SYNC_FIRST + v_sync;

    --! The active level of the sync outputs
    function active_level(positive_polarity: boolean) return std_ulogic is
    begin
        if positive_polarity then
            return '1';
        else
            return '0';
        end if;
    end function;
    constant SYNC_ACTIVE: std_ulogic := active_level(positive_sync);

    signal x_count: natural range 0 to H_TOTAL - 1 := 0;
    signal y_count: natural range 0 to V_TOTAL - 1 := 0;
begin
    counters: process(pixel_clock)
    begin
        if rising_edge(pixel_clock) then
            if x_count = H_TOTAL - 1 then
                x_count <= 0;
                if y_count = V_TOTAL - 1 then
                    y_count <= 0;
                else
                    y_count <= y_count + 1;
                end if;
            else
                x_count <= x_count + 1;
            end if;
        end if;
    end process counters;

    decode: process(x_count, y_count)
        variable in_hsync: boolean;
        variable in_vsync: boolean;
    begin
        in_hsync := x_count >= H_SYNC_START and x_count < H_SYNC_START + h_sync;
        -- VSYNC starts and ends at the HSYNC leading edge, partway along a
        -- line
        if y_count = V_SYNC_FIRST then
            in_vsync := x_count >= H_SYNC_START;
        elsif y_count = V_SYNC_LAST then
            in_vsync := x_count < H_SYNC_START;
        else
            in_vsync := y_count > V_SYNC_FIRST and y_count < V_SYNC_LAST;
        end if;

        if in_hsync then
            hsync <= SYNC_ACTIVE;
        else
            hsync <= not SYNC_ACTIVE;
        end if;
        if in_vsync then
            vsync <= SYNC_ACTIVE;
        else
            vsync <= not SYNC_ACTIVE;
        end if;
        if x_count < h_active and y_count < v_active then
            data_enable <= '1';
        else
            data_enable <= '0';
        end if;
    end process decode;

    x <= x_count;
    y <= y_count;
end rtl;
