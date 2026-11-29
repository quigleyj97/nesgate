library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief Hides the background or sprites where they mustn't be drawn
--! @details Two outputs, for the background color and the sprite FIFO:
--!
--! - @ref Ricoh_2C02_Signal_CLPB: hide the background, outside the visible
--!   dots (@ref Ricoh_2C02_Signal_VIS), in the left 8 pixels while
--!   background clipping is on (@ref Ricoh_2C02_Signal_CLIP_B), or while the
--!   background is disabled (@ref Ricoh_2C02_Signal_BGE).
--! - @ref Ricoh_2C02_Signal_CLPO: the same for the sprites
--!   (@ref Ricoh_2C02_Signal_CLIP_O, @ref Ricoh_2C02_Signal_OBE).
--!
--! `VIS` and `CLIP_B` are latched during `/PCLK`, and `CLPB` is their NOR with
--! `BGE`. `CLPO`'s NOR is latched again during `/PCLK`, behind the `VIS`
--! latch, so both outputs change during `/PCLK` and hold through the next
--! PCLK. The die's `/CLPB` is high while the background is shown, so
--! `CLPB` here is its complement; `CLPO` is the die's own level.
--!
--! The latches are sampled on the @ref metaclock while `/PCLK` is high.
entity clipper is
    port(
        --! `/PCLK`
        n_pclk: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_VIS
        visible_VIS: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_CLIP_B
        clip_background_CLIP_B: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_CLIP_O
        clip_objects_CLIP_O: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_BGE
        background_enable_BGE: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OBE
        objects_enable_OBE: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_CLPB
        clip_background_CLPB: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_CLPO
        clip_objects_CLPO: out std_ulogic;
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity clipper;

architecture rtl of clipper is
    --! `nvis_latch`: the die stores `/VIS`
    signal visible: std_ulogic := '0';
    --! `clipb_latch`
    signal clip_background: std_ulogic := '0';
    --! `clipo_latch`: sprites shown (the die's NOR, before its inverter)
    signal show_objects: std_ulogic := '0';
begin
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if n_pclk = '1' then
                visible <= visible_VIS;
                clip_background <= clip_background_CLIP_B;
                show_objects <= visible and not clip_objects_CLIP_O and objects_enable_OBE;
            end if;
        end if;
    end process;

    clip_background_CLPB <= not (visible and not clip_background and background_enable_BGE);
    clip_objects_CLPO <= not show_objects;
end architecture rtl;
