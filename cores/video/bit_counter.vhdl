--! @file bit_counter.vhdl
--! @brief Counts the ones in a vector
--! @details The @ref tmds_encoder counts the ones in each byte twice: in the
--! video data, to choose between XOR and XNOR encoding, and in the encoded
--! byte, to keep the line's DC balance.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity bit_counter is
    generic (
        --! How wide the input is
        port_width: natural := 8
    );
    port (
        --! The vector to count the ones in
        input_data: in std_ulogic_vector(port_width - 1 downto 0);
        --! How many ones are in it
        count: out integer range 0 to port_width
    );
end bit_counter;

architecture rtl of bit_counter is
begin
    process(input_data)
        variable r_count: integer range 0 to port_width := 0;
    begin
        r_count := 0;
        for i in input_data'range loop
            if input_data(i) = '1' then
                r_count := r_count + 1;
            end if;
        end loop;
        count <= r_count;
    end process;
end rtl;
