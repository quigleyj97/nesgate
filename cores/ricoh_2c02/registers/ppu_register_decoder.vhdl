library ieee;
use ieee.std_logic_1164.all;

--! @file
--! @brief The register decoder: turns RS0-RS2, R/W and `/CS` into a strobe
--! for each register access
--! @details Three parts:
--!
--! - **R/W decoder.** @ref Ricoh_2C02_Signal_RD and
--!   @ref Ricoh_2C02_Signal_WR, which turn the data pins around: the CPU is
--!   reading or writing a register.
--! - **Register select.** A NOR per strobe of RS0-RS2 (or their
--!   complements), R/W, and for `$PPUSCROLL` and `$PPUADDR` the write toggle. The die
--!   doesn't gate them with `/CS`; every block that uses one NORs it with
--!   `/CS` itself, so this entity does that once, and each strobe is high
--!   for as long as the CPU's access lasts.
--! - **The write toggle** (NESdev's `w`). Two latches in a loop make a
--!   flip-flop that toggles as each `$PPUSCROLL` or `$PPUADDR` write ends, so
--!   successive writes alternate between the first-write strobes
--!   (@ref Ricoh_2C02_Signal_W5_1, @ref Ricoh_2C02_Signal_W6_1) and the second
--!   (@ref Ricoh_2C02_Signal_W5_2, @ref Ricoh_2C02_Signal_W6_2). The two
--!   registers share it. Reading `$PPUSTATUS` (@ref Ricoh_2C02_Signal_R2) and
--!   @ref Ricoh_2C02_Signal_RC clear it, so the next write is a first write.
--!
--! Since the toggle only flips once a write has ended, a write's strobe holds
--! steady for the whole access. The latches are sampled on the
--! @ref metaclock.
entity ppu_register_decoder is
    port(
        --! The RS0-RS2 pins: the register, `$PPUCTRL`-`$PPUDATA`
        register_select_RS: in std_ulogic_vector(2 downto 0);
        --! The R/W pin
        read_not_write_R_NOT_W: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_CS: the `/CS` pin, inverted
        chip_select_CS: in std_ulogic;
        --! @ref Ricoh_2C02_Signal_RC
        register_clear_RC: in std_ulogic;

        --! @ref Ricoh_2C02_Signal_RD
        cpu_read_RD: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_WR
        cpu_write_WR: out std_ulogic;

        --! @ref Ricoh_2C02_Signal_W0
        write_W0: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_W1
        write_W1: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_R2
        read_R2: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_W3
        write_W3: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_W4
        write_W4: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_R4
        read_R4: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_W5_1
        write_W5_1: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_W5_2
        write_W5_2: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_W6_1
        write_W6_1: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_W6_2
        write_W6_2: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_W7
        write_W7: out std_ulogic;
        --! @ref Ricoh_2C02_Signal_R7
        read_R7: out std_ulogic;

        --! @ref metaclock
        metaclock: in std_ulogic
    );
end entity ppu_register_decoder;

architecture rtl of ppu_register_decoder is
    --! The register number, decoded
    signal selected: std_ulogic_vector(0 to 7);
    signal reading: std_ulogic;
    signal writing: std_ulogic;

    --! The toggle's output latch, `SecondWrite`: the next `$PPUSCROLL`/`$PPUADDR`
    --! write is the second of a pair
    signal second_write: std_ulogic := '0';
    --! Its input latch: the next value, taken while a write lasts
    signal toggled: std_ulogic := '0';

    signal w5_1: std_ulogic;
    signal w5_2: std_ulogic;
    signal w6_1: std_ulogic;
    signal w6_2: std_ulogic;
    signal r2: std_ulogic;
    --! Any `$PPUSCROLL` or `$PPUADDR` write (the die's `/W56`, inverted)
    signal w56: std_ulogic;
begin
    -- Each strobe's NOR has RS0-RS2 or their complements as inputs, so it
    -- matches one register
    decode: process(register_select_RS)
    begin
        selected <= (others => '0');
        case register_select_RS is
            when "000" => selected(0) <= '1';
            when "001" => selected(1) <= '1';
            when "010" => selected(2) <= '1';
            when "011" => selected(3) <= '1';
            when "100" => selected(4) <= '1';
            when "101" => selected(5) <= '1';
            when "110" => selected(6) <= '1';
            when "111" => selected(7) <= '1';
            when others => null;
        end case;
    end process;

    reading <= read_not_write_R_NOT_W and chip_select_CS;
    writing <= not read_not_write_R_NOT_W and chip_select_CS;

    w5_1 <= selected(5) and writing and not second_write;
    w5_2 <= selected(5) and writing and second_write;
    w6_1 <= selected(6) and writing and not second_write;
    w6_2 <= selected(6) and writing and second_write;
    w56 <= w5_1 or w5_2 or w6_1 or w6_2;
    r2 <= selected(2) and reading;

    toggle: process(metaclock)
    begin
        if rising_edge(metaclock) then
            if (register_clear_RC or r2) = '1' then
                toggled <= '0';
                second_write <= '0';
            elsif w56 = '1' then
                toggled <= not second_write;
            else
                second_write <= toggled;
            end if;
        end if;
    end process;

    cpu_read_RD <= reading;
    cpu_write_WR <= writing;

    write_W0 <= selected(0) and writing;
    write_W1 <= selected(1) and writing;
    read_R2 <= r2;
    write_W3 <= selected(3) and writing;
    write_W4 <= selected(4) and writing;
    read_R4 <= selected(4) and reading;
    write_W5_1 <= w5_1;
    write_W5_2 <= w5_2;
    write_W6_1 <= w6_1;
    write_W6_2 <= w6_2;
    write_W7 <= selected(7) and writing;
    read_R7 <= selected(7) and reading;
end architecture rtl;
