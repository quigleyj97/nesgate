library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The video generator: the composite signal's colour, luma, sync and
--! burst
--! @details The 2C02 makes its composite video directly: each half `CLK`
--! (about 23.3 ns on NTSC), its DAC connects the `VOUT` pin to one of ten
--! levels of a resistor ladder, and optionally attenuates it. This entity is
--! everything up to the ladder, so its output is which level is selected,
--! and whether it's attenuated, every half `CLK`.
--!
--! **Phase shifter.** Six shift register bits, each a latch open during
--! `CLK` and one open during `/CLK`, make a ring that repeats every 6 `CLK`
--! cycles, the colour subcarrier (3.58 MHz). Its taps (`PZ`) are 12 square
--! waves, each high for 6 of the 12 half `CLK`s, spaced a half `CLK` (30
--! degrees) apart. It runs freely, so a dot (8 half `CLK`s) starts at a
--! different phase each time. @ref Ricoh_2C02_Signal_RES stops it.
--!
--! **Chroma decoder.** The chroma (@ref Ricoh_2C02_Signal_CC) is latched
--! during PCLK and then `/PCLK`, and decoded by a NOR-plane PLA with a row
--! for each hue. Hue `$x1`-`$xC` picks the tap whose wave is in its phase,
--! each hue a half `CLK` ahead of the one before it. Hue `$x0` is always on
--! its high level, and `$xD` always on its low level. `$xE` and `$xF` raise
--! `PBLACK`, which blanks the dot to black. During the colour burst
--! (@ref Ricoh_2C02_Signal_BURST), chroma bit 3 is forced high, and the
--! picture's chroma is 0, so the burst is hue 8.
--!
--! **Luma decoder.** The luma (@ref Ricoh_2C02_Signal_LL) picks one of four
--! pairs of levels while `POUT` is high: the dot is in the picture
--! (@ref Ricoh_2C02_Signal_PICTURE) and not `PBLACK`. The chroma's wave
--! then switches between the pair's low and high level.
--!
--! **Emphasis.** Each of @ref Ricoh_2C02_Signal_TR "TR",
--! @ref Ricoh_2C02_Signal_TG "TG" and @ref Ricoh_2C02_Signal_TB "TB"
--! attenuates the signal while the wave of hue `$xC`, `$x4` and `$x8`
--! respectively is high: 6 of 12 half `CLK`s for one bit, 10 for two, all
--! 12 for three. Only while `POUT` is high, so `$xE`, `$xF` and blanking
--! aren't affected.
--!
--! **Output.** @ref Ricoh_2C02_Signal_SYNC, `BURST`, `POUT` and the black
--! level are latched during `/PCLK`. `dac_level_L` is the DAC's lines,
--! `L0`-`L9`, one per ladder tap, exactly one of them high, in order of
--! voltage. The voltages are NESdev's, measured on a terminated 2C02
--! (`TINT` is NESdev's attenuated level, about 0.82 times as high), and
--! the nodes are Visual 2C02's:
--!
--! | Line | Level | Volts | With `TINT` | Visual 2C02 |
--! |---|---|---|---|---|
--! | L0 | Sync | 0.048 | | 751 `vid_sync_l` |
--! | L1 | Colour burst, low | 0.148 | | 4941 `vid_burst_l` |
--! | L2 | Luma 0, low (`$0D`) | 0.228 | 0.192 | 5538 `vid_luma0_l` |
--! | L3 | Black and blanking; luma 1, low (`$1D`) | 0.312 | 0.256 | 787 `vid_sync_h`, 5835 `vid_luma1_l` |
--! | L4 | Colour burst, high | 0.524 | | 4942 `vid_burst_h` |
--! | L5 | Luma 2, low (`$2D`) | 0.552 | 0.448 | 5912 `vid_luma2_l` |
--! | L6 | Luma 0, high (`$00`) | 0.616 | 0.500 | 5556 `vid_luma0_h` |
--! | L7 | Luma 1, high (`$10`) | 0.840 | 0.676 | 5842 `vid_luma1_h` |
--! | L8 | Luma 3, low (`$3D`) | 0.880 | 0.712 | 5805 `vid_luma3_l` |
--! | L9 | Luma 2 and 3, high (`$20`, `$30`) | 1.100 | 0.896 | 5925 `vid_luma2_h`, 5784 `vid_luma3_h` |
--!
--! L3 is both the blanking level and luma 1's low level, and L9 both luma
--! 2's and luma 3's high level, which is why `$20` and `$30` look the same.
--!
--! `pixel_color` and `pixel_POUT` aren't on the die: they're the colour the
--! decoders are working on, and `POUT`, for a digital converter (RGB or
--! HDMI) that would rather look the colour up in a palette. Emphasis is
--! `$PPUMASK` bits 5-7, which the generator applies live, without a latch.
--!
--! The `CLK` latches and the PCLK latches are sampled on the @ref metaclock
--! while their enable is high. Each half `CLK` must last at least one
--! metaclock cycle, and `PBLACK` goes through two `/PCLK` latches in a row,
--! so each PCLK phase must last at least two.
entity video_generator is
    port(
        --! @ref Ricoh_2C02_CLK "CLK", the master clock
        clock_CLK: in std_ulogic;
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_RES: stops the phase shifter
        reset_RES: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_CC, the chroma, from the @ref color_ram
        chroma_CC: in std_ulogic_vector(3 downto 0);
        --! @ref Ricoh_2C02_Signal_LL, the luma, from the @ref color_ram
        luma_LL: in std_ulogic_vector(1 downto 0);
        --! @ref Ricoh_2C02_Signal_PICTURE: the dot is in the picture
        picture_PICTURE: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_SYNC
        sync_SYNC: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BURST
        burst_BURST: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_TR: emphasize red (`$PPUMASK` bit 5)
        emphasis_red_TR: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_TG: emphasize green (`$PPUMASK` bit 6)
        emphasis_green_TG: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_TB: emphasize blue (`$PPUMASK` bit 7)
        emphasis_blue_TB: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_L: the DAC level, one line per ladder
        --! tap, in order of voltage (see the table above)
        dac_level_L: out std_ulogic_vector(9 downto 0);
        --! @ref Ricoh_2C02_Signal_TINT: attenuate the level (emphasis)
        tint_TINT: out std_ulogic;
        --! The colour the decoders are working on: luma in bits 4-5, chroma
        --! in 0-3. Not on the die.
        pixel_color: out std_ulogic_vector(5 downto 0);
        --! `POUT`: the dot shows `pixel_color`. Low during blanking and for
        --! `$xE`/`$xF`, which are black.
        pixel_POUT: out std_ulogic;
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity video_generator;

architecture rtl of video_generator is
    --! The chroma decoder's rows, over the lines `/A3 A3 /A2 A2 /A1 A1 /A0
    --! A0`, left to right: a `1` pulls the row low while that line is high.
    --! Row `k` drives phase `k` (`PZ`), except row 4 (hue 0), which is on at
    --! every phase.
    type chroma_plane_t is array(0 to 12) of std_ulogic_vector(7 downto 0);
    constant CHROMA_PLANE: chroma_plane_t := (
        "10100101", -- Hue 12
        "01100110", -- Hue 5
        "10011001", -- Hue 10
        "01011010", -- Hue 3
        "01010101", -- Hue 0
        "10010101", -- Hue 8
        "01010110", -- Hue 1
        "01101001", -- Hue 6
        "10011010", -- Hue 11
        "01100101", -- Hue 4
        "10010110", -- Hue 9
        "01011001", -- Hue 2
        "01101010"  -- Hue 7
    );
    --! The phase shifter's bits, 0 to 5: the latch open during `CLK`
    signal shift_in: std_ulogic_vector(5 downto 0) := (others => '0');
    --! ... and the one open during `/CLK`
    signal shift_out: std_ulogic_vector(5 downto 0) := (others => '0');
    --! Each bit's output, between its two latches
    signal shift_value: std_ulogic_vector(5 downto 0);
    --! Each bit's input
    signal shift_n_in: std_ulogic_vector(5 downto 0);
    --! The phase taps: hue `k`'s wave is high while its tap is low. Tap 4
    --! isn't connected.
    signal PZ: std_ulogic_vector(12 downto 0);
    --! The chroma, latched during PCLK, then `/PCLK`
    signal chroma_1: std_ulogic_vector(3 downto 0) := (others => '0');
    signal chroma_2: std_ulogic_vector(3 downto 0) := (others => '0');
    --! The decoder's address lines: the chroma, with bit 3 forced high in
    --! the burst
    signal chroma: std_ulogic_vector(3 downto 0);
    --! The decoder's input lines, in the same order as `CHROMA_PLANE`
    signal chroma_lines: std_ulogic_vector(7 downto 0);
    --! The decoder's rows
    signal hue: std_ulogic_vector(12 downto 0);
    --! `PBLACK`: hue `$xE` or `$xF`
    signal PBLACK: std_ulogic;
    --! The chroma wave is on its high level
    signal wave_high: std_ulogic;
    --! `SYNC`, `BURST`, `POUT` and not black, latched during `/PCLK`
    signal sync_latch: std_ulogic := '0';
    signal burst_latch: std_ulogic := '0';
    signal POUT: std_ulogic := '0';
    signal black_latch: std_ulogic := '0';
    --! `LU0`-`LU3`: the luma decoder's outputs
    signal LU: std_ulogic_vector(3 downto 0);
    --! Each luma level's low and high taps
    signal luma_low: std_ulogic_vector(3 downto 0);
    signal luma_high: std_ulogic_vector(3 downto 0);
begin
    -- #region Phase shifter
    shift_value <= not shift_in when reset_RES = '0' else (others => '0');

    PZ(0) <= shift_value(5);
    PZ(2) <= shift_value(4);
    PZ(3) <= not shift_out(4);
    PZ(4) <= '0';
    PZ(5) <= shift_value(3);
    PZ(6) <= not shift_out(3);
    PZ(7) <= shift_value(2);
    PZ(8) <= not shift_out(2);
    PZ(9) <= shift_value(1);
    PZ(10) <= not shift_out(1);
    PZ(11) <= shift_value(0);
    PZ(12) <= not shift_out(0);
    -- Bit 5 closes the ring: it takes tap 6 inverted, and feeds bit 4
    -- through a gate that keeps the ring at one wave per 6 CLK cycles
    PZ(1) <= not (shift_out(5) or (PZ(6) and not PZ(3)));
    shift_n_in <= (5 => not PZ(6), 4 => PZ(1), 3 => PZ(3), 2 => PZ(6), 1 => PZ(8), 0 => PZ(10));
    -- #endregion

    -- #region Chroma decoder
    chroma <= (chroma_2(3) or burst_latch) & chroma_2(2 downto 0);

    lines: process(chroma)
    begin
        for i in 0 to 3 loop
            chroma_lines(2 * i) <= chroma(i);
            chroma_lines(2 * i + 1) <= not chroma(i);
        end loop;
    end process;

    rows: process(chroma_lines)
    begin
        for row in CHROMA_PLANE'range loop
            if (CHROMA_PLANE(row) and chroma_lines) = "00000000" then
                hue(row) <= '1';
            else
                hue(row) <= '0';
            end if;
        end loop;
    end process;

    PBLACK <= chroma(1) and chroma(2) and chroma(3);

    wave: process(hue, PZ)
        variable high: std_ulogic;
    begin
        -- Hue 0 has no tap: it's high at every phase
        high := hue(4);
        for row in CHROMA_PLANE'range loop
            if row /= 4 then
                high := high or (hue(row) and not PZ(row));
            end if;
        end loop;
        wave_high <= high;
    end process;
    -- #endregion

    -- #region Luma decoder and DAC
    LU(0) <= POUT and not luma_LL(1) and not luma_LL(0);
    LU(1) <= POUT and not luma_LL(1) and luma_LL(0);
    LU(2) <= POUT and luma_LL(1) and not luma_LL(0);
    LU(3) <= POUT and luma_LL(1) and luma_LL(0);

    luma_high <= LU and (3 downto 0 => wave_high);
    luma_low <= LU and not (3 downto 0 => wave_high);

    dac_level_L(0) <= sync_latch;
    dac_level_L(1) <= burst_latch and not wave_high;
    dac_level_L(2) <= luma_low(0);
    dac_level_L(3) <= not black_latch or luma_low(1);
    dac_level_L(4) <= burst_latch and wave_high;
    dac_level_L(5) <= luma_low(2);
    dac_level_L(6) <= luma_high(0);
    dac_level_L(7) <= luma_high(1);
    dac_level_L(8) <= luma_low(3);
    dac_level_L(9) <= luma_high(2) or luma_high(3);

    tint_TINT <= POUT and ((emphasis_red_TR and not PZ(0))
        or (emphasis_green_TG and not PZ(9))
        or (emphasis_blue_TB and not PZ(5)));
    -- #endregion

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if clock_CLK = '1' then
                shift_in <= shift_n_in;
            else
                shift_out <= shift_value;
            end if;

            if pclk = '1' then
                chroma_1 <= chroma_CC;
            end if;
            if n_pclk = '1' then
                chroma_2 <= chroma_1;
                burst_latch <= burst_BURST;
                sync_latch <= sync_SYNC;
                POUT <= picture_PICTURE and not PBLACK;
                black_latch <= (picture_PICTURE and not PBLACK) or sync_SYNC or burst_BURST;
            end if;
        end if;
    end process;

    pixel_color <= luma_LL & chroma_2;
    pixel_POUT <= POUT;
end architecture rtl;
