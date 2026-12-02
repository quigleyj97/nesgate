library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The `$PPUDATA` read buffer
--! @details A read of `$PPUDATA` doesn't return VRAM at the current address,
--! but the byte the previous read fetched: the CPU's read only starts the
--! fetch, which the @ref vram_controller runs a few dots later, and the byte
--! lands here. So a program reading VRAM has to throw the first read away.
--!
--! The buffer is a latch on @ref Ricoh_2C02_PD, open while
--! @ref Ricoh_2C02_Signal_PD_RB is high, and cleared by
--! @ref Ricoh_2C02_Signal_RC. It drives @ref Ricoh_2C02_DB while
--! @ref Ricoh_2C02_Signal_XRB is low, which is during a `$PPUDATA` read outside
--! the palette, and releases it (all ones) otherwise.
--!
--! The latch is sampled on the @ref metaclock while its enable is high.
entity read_buffer is
    port(
        --! @ref Ricoh_2C02_Signal_RC
        register_clear_RC: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_PD_RB
        data_to_read_buffer_PD_RB: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_XRB
        disconnect_read_buffer_XRB: in std_ulogic;
        --! @ref Ricoh_2C02_PD
        bus_PD_in: in std_ulogic_vector(7 downto 0);
        --! The buffer on @ref Ricoh_2C02_DB, or all ones when released
        bus_DB_out: out std_ulogic_vector(7 downto 0);
        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity read_buffer;

architecture rtl of read_buffer is
    signal buffered: std_ulogic_vector(7 downto 0) := (others => '0');
begin
    process(metaclock)
    begin
        if rising_edge(metaclock) then
            if register_clear_RC = '1' then
                buffered <= (others => '0');
            elsif data_to_read_buffer_PD_RB = '1' then
                buffered <= bus_PD_in;
            end if;
        end if;
    end process;

    bus_DB_out <= buffered when disconnect_read_buffer_XRB = '0' else (others => '1');
end architecture rtl;
