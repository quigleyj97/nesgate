library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief A standard NES controller, for a controller port of the
--! @ref motherboard
--! @details The standard controller is a CD4021 8-bit shift register, with a
--! button on each parallel input:
--!
--! - While the strobe (`OUT0`) is high, the register is in parallel mode,
--!   and keeps loading the buttons. A pressed button pulls its input low.
--! - Once the strobe is low, each rising edge of the port's clock (the
--!   2A03's `/IN0` or `/IN1`, which rises as the read of `$4016` or `$4017`
--!   ends) shifts the register toward D0, A first, then B, Select, Start,
--!   Up, Down, Left and Right.
--! - Its serial input is grounded, so after all eight buttons have been
--!   read, the line stays low, which the console reads as pressed.
--!
--! D0 is the register's output. Nothing drives D3 or D4 on a standard
--! controller, so they're pulled high (`controller_data`'s bits 3 and 4), and
--! bits 1 and 2 aren't on the port, so they're high too. That's the
--! `controller_*_data` port of the @ref motherboard and @ref console.
--!
--! The strobe and clock are sampled on the @ref metaclock, and the buttons
--! should be too: synchronize them to it first.
entity standard_controller is
    port(
        --! @ref metaclock
        metaclock: in std_ulogic;
        --! The buttons held down: A, B, Select, Start, Up, Down, Left and
        --! Right, in bits 0 to 7
        buttons: in std_ulogic_vector(7 downto 0);
        --! The port's strobe: `OUT0`
        strobe: in std_ulogic;
        --! The port's clock: `/IN0` or `/IN1`
        clock: in std_ulogic;
        --! The port's data lines, by the data bit they're buffered onto: D0 in
        --! bit 0, D3 and D4 in bits 3 and 4
        controller_data: out std_ulogic_vector(4 downto 0)
    );
end entity standard_controller;

architecture rtl of standard_controller is
    --! The shift register, as the lines' levels (low for a pressed button),
    --! the next one out in bit 0
    signal shift_register: std_ulogic_vector(7 downto 0) := (others => '1');
    signal clock_last: std_ulogic := '1';
begin
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            clock_last <= clock;
            if strobe = '1' then
                shift_register <= not buttons;
            elsif clock = '1' and clock_last = '0' then
                shift_register <= '0' & shift_register(7 downto 1);
            end if;
        end if;
    end process;

    controller_data <= "1111" & shift_register(0);
end architecture rtl;
