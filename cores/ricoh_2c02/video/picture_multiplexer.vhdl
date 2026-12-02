library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The picture multiplexer, which picks each dot's palette address
--! @details Each dot, the multiplexer decides which colour goes to the
--! palette (@ref color_ram): the background's (@ref Ricoh_2C02_Signal_BGC),
--! the sprite's (@ref Ricoh_2C02_Signal_ZCOL), the one on the EXT pins
--! (@ref Ricoh_2C02_Signal_EXT_IN), or the tile counter's TH as a direct
--! palette address (@ref Ricoh_2C02_Signal_THO). It's a cascade of three
--! multiplexers, with latches between them:
--!
--! 1. **Background or sprite.** `OCOL` picks the sprite's colour when the
--!    sprite's pixel is opaque (its pattern bits, ZCOL0-1, aren't both 0),
--!    unless the background's pixel is opaque too and the sprite is behind
--!    it (@ref Ricoh_2C02_Signal_ZPRIO low). `OCOL` is also bit 4 of the
--!    palette address, so sprites use the palettes at `$3F10`-`$3F1F`. The
--!    pick is latched during `/PCLK`, and is the colour the
--!    `EXT` pins output in master mode (@ref Ricoh_2C02_Signal_EXT_OUT).
--! 2. **EXT.** When both pixels are transparent, the colour comes from the
--!    EXT pins instead, with bit 4 low. In slave mode the pins are the
--!    colour from a master PPU. In master mode, or on a stock console whose
--!    EXT pins are grounded, the pads hold it at 0, so the dot shows palette
--!    entry 0, the backdrop. Latched during the next PCLK.
--! 3. **Direct colour.** While @ref Ricoh_2C02_Signal_TH_MUX is high, the
--!    palette address is THO0-4, the tile counter's coarse X, latched during
--!    PCLK. That's how the CPU reaches the palette through `$PPUDATA`, and why
--!    the screen shows the colour the VRAM address points at while rendering
--!    is off and it's in `$3F00`-`$3FFF`.
--!
--! So a dot's colours, presented during one dot (the sprite's and its
--! priority by its PCLK, the background's through its `/PCLK`), give its
--! palette address from the next dot's PCLK, which the colour RAM reads
--! during that dot's `/PCLK`. A direct colour comes through in the same
--! PCLK it's latched.
--!
--! The die keeps the sprite colour's pattern bits (`/ZCOL0`, `/ZCOL1`), the
--! sprite priority (`/ZPRIO`) and the EXT output (`/EXT0-3 OUT`) inverted.
--! The ports here are all true.
--!
--! Every latch is sampled on the @ref metaclock while its enable is high. A
--! direct colour's bit 4 goes through two PCLK latches in a row, so each
--! phase must last at least three metaclock cycles.
entity picture_multiplexer is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BGC, the background's colour: bits 0-1
        --! are its pattern, bits 2-3 its palette
        background_color_BGC: in std_ulogic_vector(3 downto 0);
        --! @ref Ricoh_2C02_Signal_ZCOL, the sprite's colour: bits 0-1 are
        --! its pattern, bits 2-3 its palette
        sprite_color_ZCOL: in std_ulogic_vector(3 downto 0);
        --! @ref Ricoh_2C02_Signal_ZPRIO: high when the sprite is in front of
        --! the background
        sprite_priority_ZPRIO: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_EXT_IN, the colour from the EXT pins (0
        --! in master mode)
        ext_in_EXT_IN: in std_ulogic_vector(3 downto 0);
        --! @ref Ricoh_2C02_Signal_THO, the tile counter's coarse X
        tile_h_THO: in std_ulogic_vector(4 downto 0);
        --! @ref Ricoh_2C02_Signal_TH_MUX: use THO as the palette address
        direct_color_TH_MUX: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_PAL, the palette address
        palette_address_PAL: out std_ulogic_vector(4 downto 0);
        --! @ref Ricoh_2C02_Signal_EXT_OUT, the colour for the EXT pins
        ext_out_EXT_OUT: out std_ulogic_vector(3 downto 0);
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity picture_multiplexer;

architecture rtl of picture_multiplexer is
    --! The sprite's colour, latched during PCLK (the die's step 1 latch)
    signal sprite_color: std_ulogic_vector(3 downto 0) := (others => '0');
    --! The sprite's priority, latched during PCLK
    signal sprite_priority: std_ulogic := '0';
    --! The background's pixel is opaque
    signal background_opaque: std_ulogic;
    --! The sprite's pixel is opaque
    signal sprite_opaque: std_ulogic;
    --! `OCOL`: the sprite's colour wins
    signal OCOL: std_ulogic;
    --! The colour `OCOL` picks
    signal picked_color: std_ulogic_vector(3 downto 0);
    --! The picked colour, latched during `/PCLK` (step 2)
    signal picked_latch: std_ulogic_vector(3 downto 0) := (others => '0');
    --! `OCOL`, latched during `/PCLK`
    signal ocol_latch: std_ulogic := '0';
    --! The background's and sprite's opacity, latched during `/PCLK`
    signal background_opaque_latch: std_ulogic := '0';
    signal sprite_opaque_latch: std_ulogic := '0';
    --! `EXT`: neither pixel is opaque, so take the EXT pins' colour
    signal EXT: std_ulogic;
    --! The colour after the EXT multiplexer, latched during PCLK (step 3)
    signal ext_latch: std_ulogic_vector(3 downto 0) := (others => '0');
    --! THO0-4, latched during PCLK
    signal direct_latch: std_ulogic_vector(4 downto 0) := (others => '0');
    --! Bit 4 of the palette address, latched during PCLK
    signal pal4_latch: std_ulogic := '0';
begin
    background_opaque <= background_color_BGC(0) or background_color_BGC(1);
    sprite_opaque <= sprite_color(0) or sprite_color(1);
    OCOL <= sprite_opaque and not (background_opaque and not sprite_priority);
    picked_color <= sprite_color when OCOL = '1' else background_color_BGC;
    EXT <= not (background_opaque_latch or sprite_opaque_latch);

    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if pclk = '1' then
                sprite_color <= sprite_color_ZCOL;
                sprite_priority <= sprite_priority_ZPRIO;
                direct_latch <= tile_h_THO;
                if EXT = '1' then
                    ext_latch <= ext_in_EXT_IN;
                else
                    ext_latch <= picked_latch;
                end if;
                if direct_color_TH_MUX = '1' then
                    pal4_latch <= direct_latch(4);
                else
                    pal4_latch <= ocol_latch;
                end if;
            end if;
            if n_pclk = '1' then
                picked_latch <= picked_color;
                ocol_latch <= OCOL;
                background_opaque_latch <= background_opaque;
                sprite_opaque_latch <= sprite_opaque;
            end if;
        end if;
    end process;

    palette_address_PAL(3 downto 0) <= direct_latch(3 downto 0) when direct_color_TH_MUX = '1'
        else ext_latch;
    palette_address_PAL(4) <= pal4_latch;
    ext_out_EXT_OUT <= picked_color;
end architecture rtl;
