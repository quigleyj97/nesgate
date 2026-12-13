--! @file usb_definitions.vhdl
--! @brief Low-speed USB's bit rate, packet IDs and CRCs, shared by the
--! @ref usb_transmitter, @ref usb_receiver and @ref usb_host
--! @details Section numbers are the USB 2.0 specification's.

library ieee;
use ieee.std_logic_1164.all;

package usb_definitions is
    --! Low speed's bit rate, in bits a second (section 7.1.11)
    constant LOW_SPEED_BIT_RATE: positive := 1_500_000;

    -- Packet IDs (section 8.3.1, Table 8-1). The PID byte sends these 4 bits
    -- first, then their complement as a check.
    constant PID_OUT: std_ulogic_vector(3 downto 0) := "0001";
    constant PID_IN: std_ulogic_vector(3 downto 0) := "1001";
    constant PID_SETUP: std_ulogic_vector(3 downto 0) := "1101";
    constant PID_DATA0: std_ulogic_vector(3 downto 0) := "0011";
    constant PID_DATA1: std_ulogic_vector(3 downto 0) := "1011";
    constant PID_ACK: std_ulogic_vector(3 downto 0) := "0010";
    constant PID_NAK: std_ulogic_vector(3 downto 0) := "1010";
    constant PID_STALL: std_ulogic_vector(3 downto 0) := "1110";

    -- CRCs (section 8.3.5): each generator polynomial, without its highest
    -- term, and the remainder a checker ends with when nothing went wrong
    constant CRC5_POLYNOMIAL: std_ulogic_vector(4 downto 0) := "00101";
    constant CRC5_RESIDUAL: std_ulogic_vector(4 downto 0) := "01100";
    constant CRC16_POLYNOMIAL: std_ulogic_vector(15 downto 0) := "1000000000000101";
    constant CRC16_RESIDUAL: std_ulogic_vector(15 downto 0) := "1000000000001101";

    --! One bit of a CRC, as section 8.3.5 describes it: the remainder's high
    --! bit XOR the data bit says whether to XOR in the polynomial after
    --! shifting the remainder left. Remainders start as all ones.
    function crc_step(
        remainder: std_ulogic_vector;
        data_bit: std_ulogic;
        polynomial: std_ulogic_vector
    ) return std_ulogic_vector;

    --! The vector with its bits in the opposite order
    function reversed(value: std_ulogic_vector) return std_ulogic_vector;
end package usb_definitions;

package body usb_definitions is
    function crc_step(
        remainder: std_ulogic_vector;
        data_bit: std_ulogic;
        polynomial: std_ulogic_vector
    ) return std_ulogic_vector is
        variable result: std_ulogic_vector(remainder'length - 1 downto 0) := remainder;
        variable feedback: std_ulogic;
    begin
        feedback := result(result'high) xor data_bit;
        result := result(result'high - 1 downto 0) & '0';
        if feedback = '1' then
            result := result xor polynomial;
        end if;
        return result;
    end function crc_step;

    function reversed(value: std_ulogic_vector) return std_ulogic_vector is
        variable input: std_ulogic_vector(value'length - 1 downto 0) := value;
        variable result: std_ulogic_vector(value'length - 1 downto 0);
    begin
        for i in input'range loop
            result(i) := input(input'high - i);
        end loop;
        return result;
    end function reversed;
end package body usb_definitions;
