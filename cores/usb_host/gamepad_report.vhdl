--! @file gamepad_report.vhdl
--! @brief Reads a USB gamepad's report into the NES's buttons
--! @details Takes the reports the @ref usb_host gets from a gamepad, and
--! turns them into the buttons of a @ref standard_controller: A, B, Select,
--! Start, Up, Down, Left and Right, in bits 0 to 7, high while pressed.
--!
--! **Layout.** A HID gamepad's report has no fixed layout: only its report
--! descriptor says where each button is (HID 1.11 sections 4.3 and 5.2),
--! and this doesn't read it. Instead, the generics say where to find each
--! one:
--!
--! - the D-pad as two axes, a byte each: below `$40` is left (or up), from
--!   `$C0` up is right (or down), in between is neither;
--! - A, B, Select and Start as a bit each, high while pressed.
--!
--! The defaults are the layout of the DragonRise SNES-style gamepads (USB ID
--! `0079:0011`), the usual SNES clone: an 8-byte report, with the axes in
--! bytes 3 and 4 (`$00`, `$7F` or `$FF`), X, A, B and Y in bits 4 to 7 of
--! byte 5, and Select and Start in bits 4 and 5 of byte 6.
--!
--! A report too short to hold every button is ignored. While the host isn't
--! `connected`, no button is pressed.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity gamepad_report is
    generic (
        --! The byte holding the horizontal axis
        x_byte: natural range 0 to 7 := 3;
        --! The byte holding the vertical axis
        y_byte: natural range 0 to 7 := 4;
        a_byte: natural range 0 to 7 := 5;
        a_bit: natural range 0 to 7 := 5;
        b_byte: natural range 0 to 7 := 5;
        b_bit: natural range 0 to 7 := 6;
        select_byte: natural range 0 to 7 := 6;
        select_bit: natural range 0 to 7 := 4;
        start_byte: natural range 0 to 7 := 6;
        start_bit: natural range 0 to 7 := 5
    );
    port (
        clock: in std_ulogic;
        --! The @ref usb_host's outputs
        connected: in std_ulogic;
        report_data: in std_ulogic_vector(63 downto 0);
        report_length: in natural range 0 to 8;
        report_valid: in std_ulogic;
        --! The buttons held down: A, B, Select, Start, Up, Down, Left and
        --! Right, in bits 0 to 7
        buttons: out std_ulogic_vector(7 downto 0)
    );
end entity gamepad_report;

architecture rtl of gamepad_report is
    function maximum(a, b: natural) return natural is
    begin
        if a > b then
            return a;
        end if;
        return b;
    end function;

    --! The bytes a report has to have
    constant NEEDED: positive := 1 + maximum(
        maximum(maximum(x_byte, y_byte), maximum(a_byte, b_byte)),
        maximum(select_byte, start_byte)
    );

    signal held: std_ulogic_vector(7 downto 0) := (others => '0');
begin
    process(clock)
        variable x: unsigned(7 downto 0);
        variable y: unsigned(7 downto 0);
    begin
        if rising_edge(clock) then
            if connected = '0' then
                held <= (others => '0');
            elsif report_valid = '1' and report_length >= NEEDED then
                x := unsigned(report_data(8 * x_byte + 7 downto 8 * x_byte));
                y := unsigned(report_data(8 * y_byte + 7 downto 8 * y_byte));
                held(0) <= report_data(8 * a_byte + a_bit);
                held(1) <= report_data(8 * b_byte + b_bit);
                held(2) <= report_data(8 * select_byte + select_bit);
                held(3) <= report_data(8 * start_byte + start_bit);
                held(4) <= '0';
                held(5) <= '0';
                held(6) <= '0';
                held(7) <= '0';
                if y < 16#40# then
                    held(4) <= '1';
                elsif y >= 16#C0# then
                    held(5) <= '1';
                end if;
                if x < 16#40# then
                    held(6) <= '1';
                elsif x >= 16#C0# then
                    held(7) <= '1';
                end if;
            end if;
        end if;
    end process;

    buttons <= held;
end architecture rtl;
