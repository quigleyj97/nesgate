library ieee;
use ieee.std_logic_1164.all;

--! Data input latch for the MOS 6502
--! @details On the real chip, the data input latch is open during Phi2, and
--! keeps the value on the data pins when Phi2 falls, which is when external
--! memory has settled the bus. FPGA fabric can't synthesize a level-sensitive
--! latch cleanly, so `load` is sampled on the @ref metaclock instead, and the
--! latch follows the data pins one metaclock behind while it's high.
--!
--! The latch drives a single node, which pass MOSFETs join to DB, ADH and ADL
--! (`DL/DB`, `DL/ADH`, `DL/ADL`). With two of them on, the two buses are one
--! node, so the @ref bus_multiplexer models them, along with `SB/DB` and
--! `SB/ADH`, and this entity only outputs the latched value.
entity data_input_latch is
    port(
        --! Load signal for the register from the data input
        --! Should be wired to the clock generator Phi2 output
        load: in std_ulogic;
        --! The data to be loaded into the register, maps to D0-D7
        data_in: in std_ulogic_vector(7 downto 0);
        --! The latched value, which drives the node that `DL/DB`, `DL/ADH`
        --! and `DL/ADL` join to the buses
        data_out: out std_ulogic_vector(7 downto 0);
        --! Clock to drive the latch circuitry
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity;

architecture rtl of data_input_latch is
    signal register_data: std_ulogic_vector(7 downto 0) := (others => '0');
begin
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if load = '1' then
                register_data <= data_in;
            end if;
        end if;
    end process;

    data_out <= register_data;
end architecture;
