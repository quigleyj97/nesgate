library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The sprite comparator: is a sprite on the current line?
--! @details Subtracts the byte on the object bus (@ref Ricoh_2C02_OB), taken
--! as a sprite's Y position, from the V counter, giving the row of the sprite
--! the current line falls on (@ref Ricoh_2C02_Signal_OV). The sprite is on
--! the line (@ref Ricoh_2C02_Signal_OVZ) when that row is 0-7, or 0-15 for
--! 8x16 sprites (@ref Ricoh_2C02_Signal_O_8_16).
--!
--! OB is latched while PCLK is high, by a latch on each bit beside the OAM
--! buffer. The subtractor is a ripple of borrows, built from four cells that
--! each subtract a pair of bits: the borrow between the two bits of a pair is
--! inverted, and the borrow between pairs isn't. Each pair is modeled gate by
--! gate.
--!
--! A row of 8-15 is out of range for 8x8 sprites, and any row of 16 or more
--! always is. So is a borrow out of the top bit, which can't be seen in the
--! row's bits when the Y position is more than 127 above the line: the die
--! catches that case by checking for a Y with bit 7 set against a V with bit
--! 7 clear.
--!
--! While a sprite's other three bytes are being copied
--! (@ref Ricoh_2C02_Signal_COPY_OVF), they aren't Y positions, so the
--! comparator says no sprite is in range.
--!
--! Every latch is sampled on the @ref metaclock while its enable is high.
entity sprite_comparator is
    port(
        --! @ref Ricoh_2C02_PCLK "PCLK"
        pclk: in std_ulogic;
        --! @ref Ricoh_2C02_OB, the sprite's Y position
        object_bus_OB: in std_ulogic_vector(7 downto 0);
        --! The V counter's low 8 bits
        v_in: in std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_O_8_16 (`$PPUCTRL` bit 5)
        tall_sprites_O8_16: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_COPY_OVF
        copying_COPY_OVF: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_OV: V minus the Y position
        row_OV: out std_ulogic_vector(7 downto 0);
        --! @ref Ricoh_2C02_Signal_OVZ: the sprite is on the line
        in_range_OVZ: out std_ulogic;
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity sprite_comparator;

architecture rtl of sprite_comparator is
    --! The latched object bus
    signal y_position: std_ulogic_vector(7 downto 0) := (others => '1');
    --! The row: V minus the Y position
    signal row: std_ulogic_vector(7 downto 0);
begin
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if pclk = '1' then
                y_position <= object_bus_OB;
            end if;
        end if;
    end process;

    --! Each pass of the loop is one pair cell, gate by gate, named as in the
    --! die's netlist: `n2` and `n4` are the latches' inverted outputs, and
    --! `carry` is the borrow out of the pairs below.
    subtractor: process(y_position, v_in)
        variable n1, n2, n3, n4, n5, n6, n7, n8, n9, n10, n11: std_ulogic;
        variable n12, n13, n14, n15, n16, n17, n18, n19, n20: std_ulogic;
        variable carry: std_ulogic;
        variable v_even, v_odd: std_ulogic;
    begin
        carry := '0';
        for pair in 0 to 3 loop
            v_even := v_in(2 * pair);
            v_odd := v_in(2 * pair + 1);
            n2 := not y_position(2 * pair);
            n4 := not y_position(2 * pair + 1);
            n1 := n2 nor v_even;
            n3 := n4 nand v_odd;
            n5 := v_odd nor n4;
            n6 := n2 nand v_even;
            n7 := not n3;
            n8 := not n6;
            n9 := carry nor n1;
            n10 := n6 nor n5;
            n11 := not (n1 or n5 or carry);
            n12 := n8 nor n1;
            n13 := n8 nor n9;
            n14 := n5 nor n7;
            n15 := carry and n12;
            n16 := n14 nor n13;
            n17 := n13 and n14;
            n18 := carry nor n12;
            n19 := n16 nor n17;
            n20 := n18 nor n15;
            row(2 * pair) <= not n20;
            row(2 * pair + 1) <= not n19;
            carry := not (n10 or n7 or n11);
        end loop;
    end process;

    row_OV <= row;
    in_range_OVZ <= not (
        row(7) or row(6) or row(5) or row(4)
        or (row(3) and not tall_sprites_O8_16)
        or (y_position(7) and not v_in(7))
        or copying_COPY_OVF
    );
end architecture rtl;
