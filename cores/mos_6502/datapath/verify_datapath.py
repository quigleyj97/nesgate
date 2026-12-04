from typing import TYPE_CHECKING

"""Smoke tests for the datapath core.

These check the wiring between the subunits rather than re-testing each one,
in particular that several of them can share a bus: each releases it to 'Z'
when it isn't enabled, and the bus resolves to whichever one is driving.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import Timer

if TYPE_CHECKING:
    from mos_6502_datapath import Mos6502Datapath as DUT

CONTROL_SIGNALS = [
    "phi1",
    "phi2",
    "connect_SB_DB",
    "connect_SB_ADH",
    "clear_0_ADL0",
    "clear_0_ADL1",
    "clear_0_ADL2",
    "clear_0_ADH0",
    "clear_0_ADH_1_7",
    "load_SB_AC",
    "output_enable_AC_SB",
    "output_enable_AC_DB",
    "load_SB_X",
    "output_enable_X_SB",
    "load_SB_Y",
    "output_enable_Y_SB",
    "load_SB_S",
    "output_enable_S_SB",
    "output_enable_S_ADL",
    "refresh_S_S",
    "load_ADH_ABH",
    "load_ADL_ABL",
    "load_PCL_PCL",
    "load_ADL_PCL",
    "signal_I_PC",
    "output_enable_PCL_DB",
    "output_enable_PCL_ADL",
    "load_PCH_PCH",
    "load_ADH_PCH",
    "output_enable_PCH_DB",
    "output_enable_PCH_ADH",
    "output_enable_DL_DB",
    "output_enable_DL_ADL",
    "output_enable_DL_ADH",
    "signal_R_NOT_W",
    "output_enable_P_DB",
    "signal_IR5",
    "signal_ACR",
    "signal_AVR",
    "signal_DB0_C",
    "signal_IR5_C",
    "signal_ACR_C",
    "signal_DB1_Z",
    "signal_DBZ_Z",
    "signal_DB2_I",
    "signal_IR5_I",
    "signal_DB3_D",
    "signal_IR5_D",
    "signal_DB6_V",
    "signal_AVR_V",
    "signal_1_V",
    "signal_0_V",
    "signal_DB7_N",
    "signal_BRK6E",
    "signal_B_OUT",
]

BUSES = ["databus_SB", "databus_DB", "databus_ADH", "databus_ADL"]
DRIVERS = ["drive_SB", "drive_DB", "drive_ADH", "drive_ADL"]
#: All ones: a released driver leaves the precharged bus alone
UNDRIVEN = 0xFF


async def reset(dut: "DUT"):
    """Start the metaclock, deassert every control signal, and stop driving the buses."""
    cocotb.start_soon(Clock(dut.metaclock, 1, unit="ns").start())
    for name in CONTROL_SIGNALS:
        getattr(dut, name).value = 0
    # Read mode, so the data output latch doesn't drive the data pins
    dut.signal_R_NOT_W.value = 1
    dut.signal_B_OUT.value = 1
    dut.data_in.value = 0
    for name in DRIVERS:
        getattr(dut, name).value = UNDRIVEN
    await Timer(1, unit="ns")


async def pulse(signal):
    """Assert a signal for long enough for several metaclock edges."""
    signal.value = 1
    await Timer(4, unit="ns")
    signal.value = 0
    await Timer(1, unit="ns")


async def phase(clock):
    """Run one clock phase, long enough for several metaclock edges."""
    clock.value = 1
    await Timer(4, unit="ns")
    clock.value = 0
    await Timer(1, unit="ns")


async def read_pc(dut: "DUT") -> tuple[int, int]:
    """Read the program counter from ADH/ADL, and again from DB a byte at a time."""
    dut.output_enable_PCL_ADL.value = 1
    dut.output_enable_PCH_ADH.value = 1
    await Timer(1, unit="ns")
    from_address_buses = (int(dut.databus_ADH.value) << 8) | int(dut.databus_ADL.value)
    dut.output_enable_PCL_ADL.value = 0
    dut.output_enable_PCH_ADH.value = 0

    dut.output_enable_PCL_DB.value = 1
    await Timer(1, unit="ns")
    low = int(dut.databus_DB.value)
    dut.output_enable_PCL_DB.value = 0
    dut.output_enable_PCH_DB.value = 1
    await Timer(1, unit="ns")
    high = int(dut.databus_DB.value)
    dut.output_enable_PCH_DB.value = 0
    await Timer(1, unit="ns")
    return from_address_buses, (high << 8) | low


async def load_pc(dut: "DUT", value: int):
    """Load the program counter from ADH/ADL during phi1, and latch it on phi2."""
    dut.drive_ADH.value = value >> 8
    dut.drive_ADL.value = value & 0xFF
    dut.load_ADH_PCH.value = 1
    dut.load_ADL_PCL.value = 1
    await Timer(1, unit="ns")
    await phase(dut.phi1)
    dut.load_ADH_PCH.value = 0
    dut.load_ADL_PCL.value = 0
    dut.drive_ADH.value = UNDRIVEN
    dut.drive_ADL.value = UNDRIVEN
    await phase(dut.phi2)


async def increment_pc(dut: "DUT"):
    """Refresh the PC select registers during phi1, and increment on phi2."""
    dut.load_PCH_PCH.value = 1
    dut.load_PCL_PCL.value = 1
    dut.signal_I_PC.value = 1
    await phase(dut.phi1)
    dut.load_PCH_PCH.value = 0
    dut.load_PCL_PCL.value = 0
    await phase(dut.phi2)
    dut.signal_I_PC.value = 0


async def load_from_sb(dut: "DUT", load, value: int):
    """Drive SB from outside the core, and pulse a register's load signal."""
    dut.drive_SB.value = value
    await Timer(1, unit="ns")
    await pulse(load)
    dut.drive_SB.value = UNDRIVEN
    await Timer(1, unit="ns")


@cocotb.test()
async def test_buses_precharged_when_idle(dut: "DUT"):
    """With nothing enabled, no subunit drives the internal buses, so they read
    as precharged (all ones)."""
    await reset(dut)
    for name in BUSES:
        assert getattr(dut, name).value == 0xFF, f"{name} should be precharged"


@cocotb.test()
async def test_registers_share_sb(dut: "DUT"):
    """X, Y and AC all sit on SB, and only the enabled one drives it."""
    await reset(dut)
    await load_from_sb(dut, dut.load_SB_X, 0x5A)
    await load_from_sb(dut, dut.load_SB_Y, 0xA5)
    await load_from_sb(dut, dut.load_SB_AC, 0x3C)

    for enable, expected in [
        (dut.output_enable_X_SB, 0x5A),
        (dut.output_enable_Y_SB, 0xA5),
        (dut.output_enable_AC_SB, 0x3C),
    ]:
        enable.value = 1
        await Timer(1, unit="ns")
        assert dut.databus_SB.value == expected, f"SB should be {expected:#04x}, got {dut.databus_SB.value}"
        enable.value = 0
        await Timer(1, unit="ns")
        assert dut.databus_SB.value == 0xFF, "SB should be precharged again"


@cocotb.test()
async def test_accumulator_to_db(dut: "DUT"):
    """The accumulator can drive DB, which the status register also sits on."""
    await reset(dut)
    await load_from_sb(dut, dut.load_SB_AC, 0xC3)
    dut.output_enable_AC_DB.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_DB.value == 0xC3


@cocotb.test()
async def test_status_flags_load_from_db(dut: "DUT"):
    """The status register loads its flags from DB during phi1, and outputs them."""
    await reset(dut)
    dut.drive_DB.value = 0b1100_1001
    for name in ["signal_DB0_C", "signal_DB1_Z", "signal_DB2_I", "signal_DB3_D", "signal_DB6_V", "signal_DB7_N"]:
        getattr(dut, name).value = 1
    await phase(dut.phi1)
    for name in ["signal_DB0_C", "signal_DB1_Z", "signal_DB2_I", "signal_DB3_D", "signal_DB6_V", "signal_DB7_N"]:
        getattr(dut, name).value = 0
    dut.drive_DB.value = UNDRIVEN
    await Timer(1, unit="ns")
    assert dut.carry_flag_C_OUT.value == 1
    assert dut.zero_flag_Z_OUT.value == 0
    assert dut.interrupt_disable_I_OUT.value == 0
    assert dut.decimal_flag_D_OUT.value == 1
    assert dut.overflow_flag_V_OUT.value == 1
    assert dut.negative_flag_N_OUT.value == 1

    dut.output_enable_P_DB.value = 1
    await Timer(1, unit="ns")
    # Bit 4 is B_OUT, and bit 5 is always set
    assert dut.databus_DB.value == 0b1111_1001
    dut.signal_B_OUT.value = 0
    await Timer(1, unit="ns")
    assert dut.databus_DB.value == 0b1110_1001, "Bit 4 should follow B_OUT"
    dut.signal_B_OUT.value = 1
    dut.output_enable_P_DB.value = 0

    dut.signal_0_V.value = 1
    await phase(dut.phi1)
    dut.signal_0_V.value = 0
    assert dut.overflow_flag_V_OUT.value == 0


async def load_flags(dut: "DUT", *names: str):
    """Assert the given status register load commands through a phi1 phase."""
    for name in names:
        getattr(dut, name).value = 1
    await phase(dut.phi1)
    for name in names:
        getattr(dut, name).value = 0
    await Timer(1, unit="ns")


@cocotb.test()
async def test_status_flag_sources(dut: "DUT"):
    """Every status register input besides DB is wired through, and loads only during phi1."""
    await reset(dut)

    # IR5/C, IR5/I and IR5/D load from IR5
    dut.signal_IR5.value = 1
    await load_flags(dut, "signal_IR5_C", "signal_IR5_I", "signal_IR5_D")
    dut.signal_IR5.value = 0
    assert dut.carry_flag_C_OUT.value == 1
    assert dut.interrupt_disable_I_OUT.value == 1
    assert dut.decimal_flag_D_OUT.value == 1

    # ACR/C and AVR/V load from the ALU flags
    dut.signal_ACR.value = 0
    dut.signal_AVR.value = 1
    await load_flags(dut, "signal_ACR_C", "signal_AVR_V")
    dut.signal_AVR.value = 0
    assert dut.carry_flag_C_OUT.value == 0
    assert dut.overflow_flag_V_OUT.value == 1

    # 0/V clears V, and 1/V sets it
    await load_flags(dut, "signal_0_V")
    assert dut.overflow_flag_V_OUT.value == 0
    await load_flags(dut, "signal_1_V")
    assert dut.overflow_flag_V_OUT.value == 1

    # DBZ/Z sets Z when DB is zero, and clears it when it isn't
    dut.drive_DB.value = 0x00
    await load_flags(dut, "signal_DBZ_Z")
    assert dut.zero_flag_Z_OUT.value == 1
    dut.drive_DB.value = 0x10
    await load_flags(dut, "signal_DBZ_Z")
    assert dut.zero_flag_Z_OUT.value == 0
    dut.drive_DB.value = UNDRIVEN

    # Outside phi1 (here, during phi2) a load command doesn't change the flags
    dut.signal_0_V.value = 1
    await phase(dut.phi2)
    dut.signal_0_V.value = 0
    assert dut.overflow_flag_V_OUT.value == 1, "V cleared outside phi1"


@cocotb.test()
async def test_address_registers(dut: "DUT"):
    """ABH and ABL load from ADH and ADL during phi1, and drive the address pins."""
    await reset(dut)
    dut.drive_ADH.value = 0x12
    dut.drive_ADL.value = 0x34
    dut.load_ADH_ABH.value = 1
    dut.load_ADL_ABL.value = 1
    await Timer(1, unit="ns")
    await pulse(dut.phi1)
    dut.load_ADH_ABH.value = 0
    dut.load_ADL_ABL.value = 0
    dut.drive_ADH.value = UNDRIVEN
    dut.drive_ADL.value = UNDRIVEN
    await Timer(1, unit="ns")
    assert dut.address.value == 0x1234, f"Expected address 0x1234, got {dut.address.value}"

    # The address registers hold their value without a phi1 load
    dut.drive_ADH.value = 0xFF
    dut.drive_ADL.value = 0xFF
    await pulse(dut.phi1)
    assert dut.address.value == 0x1234, "Address registers should not load without ADH/ABH and ADL/ABL"


@cocotb.test()
async def test_data_input_latch(dut: "DUT"):
    """The data input latch loads from the data pins on phi2, and drives DB and ADL."""
    await reset(dut)
    dut.data_in.value = 0x77
    await Timer(1, unit="ns")
    await pulse(dut.phi2)

    dut.output_enable_DL_DB.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_DB.value == 0x77
    dut.output_enable_DL_DB.value = 0

    dut.output_enable_DL_ADL.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_ADL.value == 0x77
    assert dut.databus_DB.value == 0xFF, "DB should be precharged again"


@cocotb.test()
async def test_data_output_latch(dut: "DUT"):
    """The data output register loads DB during phi1, and drives the data pins
    during phi2 only while writing."""
    await reset(dut)
    await load_from_sb(dut, dut.load_SB_AC, 0x6B)
    dut.output_enable_AC_DB.value = 1
    await phase(dut.phi1)
    dut.output_enable_AC_DB.value = 0

    dut.phi2.value = 1
    await Timer(1, unit="ns")
    assert dut.data_out.value == 0xFF, "DOR should release the pins while reading"
    dut.signal_R_NOT_W.value = 0
    await Timer(1, unit="ns")
    assert dut.data_out.value == 0x6B
    dut.phi2.value = 0
    await Timer(1, unit="ns")
    assert dut.data_out.value == 0xFF, "DOR should only drive during phi2"
    dut.signal_R_NOT_W.value = 1


@cocotb.test()
async def test_program_counter(dut: "DUT"):
    """PCL and PCH load from ADL and ADH, increment as one 16-bit counter, and
    drive ADL/ADH and DB."""
    await reset(dut)
    await load_pc(dut, 0x12FE)
    assert await read_pc(dut) == (0x12FE, 0x12FE)

    await increment_pc(dut)
    assert await read_pc(dut) == (0x12FF, 0x12FF)

    # PCLC carries from PCL into PCH
    await increment_pc(dut)
    assert await read_pc(dut) == (0x1300, 0x1300)

    # The program counter wraps from 0xFFFF to 0x0000
    await load_pc(dut, 0xFFFF)
    await increment_pc(dut)
    assert await read_pc(dut) == (0x0000, 0x0000)


@cocotb.test()
async def test_program_counter_loads_only_on_phi1(dut: "DUT"):
    """ADL/PCL and ADH/PCH only load the select registers during phi1."""
    await reset(dut)
    await load_pc(dut, 0x1234)

    dut.drive_ADH.value = 0x66
    dut.drive_ADL.value = 0x55
    dut.load_ADH_PCH.value = 1
    dut.load_ADL_PCL.value = 1
    await phase(dut.phi2)
    dut.load_ADH_PCH.value = 0
    dut.load_ADL_PCL.value = 0
    dut.drive_ADH.value = UNDRIVEN
    dut.drive_ADL.value = UNDRIVEN
    await Timer(1, unit="ns")

    assert await read_pc(dut) == (0x1234, 0x1234), "PC should not load from ADH/ADL during phi2"


@cocotb.test()
async def test_stack_pointer(dut: "DUT"):
    """S loads from SB, and drives SB and ADL."""
    await reset(dut)
    dut.drive_SB.value = 0xFD
    dut.load_SB_S.value = 1
    await Timer(4, unit="ns")  # long enough for the metaclock to sample it
    dut.load_SB_S.value = 0
    dut.drive_SB.value = UNDRIVEN
    # The value reaches S's outputs during phi2
    await phase(dut.phi2)
    assert dut.databus_SB.value == 0xFF, "SB should be precharged again"

    dut.output_enable_S_ADL.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_ADL.value == 0xFD
    dut.output_enable_S_ADL.value = 0
    dut.output_enable_S_SB.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_SB.value == 0xFD


@cocotb.test()
async def test_stack_pointer_refresh_through_sb(dut: "DUT"):
    """S/S refreshes S from its output latch, which S/SB joins to SB. With
    SB/DB joining the data input latch too, SB reads S AND the operand, and
    S takes that back, without SB/S (LAS)."""
    await reset(dut)
    await load_from_sb(dut, dut.load_SB_S, 0xF3)
    await phase(dut.phi2)
    dut.data_in.value = 0x5E
    await Timer(1, unit="ns")
    await pulse(dut.phi2)

    dut.output_enable_S_SB.value = 1
    dut.connect_SB_DB.value = 1
    dut.output_enable_DL_DB.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_SB.value == 0x52
    await pulse(dut.refresh_S_S)
    dut.output_enable_S_SB.value = 0
    dut.connect_SB_DB.value = 0
    dut.output_enable_DL_DB.value = 0
    await phase(dut.phi2)

    dut.output_enable_S_ADL.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_ADL.value == 0x52, "S should hold S AND the operand"


@cocotb.test()
async def test_data_input_latch_joins_buses(dut: "DUT"):
    """The data input latch drives one node, which DL/DB and DL/ADH join to
    DB and ADH, so the two buses become one node: PCL on DB pulls ADH low
    through it, as during a reset hold."""
    await reset(dut)
    await load_pc(dut, 0x040C)
    dut.data_in.value = 0xC7
    await Timer(1, unit="ns")
    await pulse(dut.phi2)

    dut.output_enable_PCL_DB.value = 1
    dut.output_enable_DL_DB.value = 1
    dut.output_enable_DL_ADH.value = 1
    await Timer(1, unit="ns")
    assert (int(dut.databus_DB.value), int(dut.databus_ADH.value)) == (0x04, 0x04)


@cocotb.test()
async def test_pass_mosfets(dut: "DUT"):
    """SB/DB and SB/ADH carry a register's value from SB to DB and ADH, and
    release them once the register stops driving SB."""
    await reset(dut)
    await load_from_sb(dut, dut.load_SB_X, 0x42)

    dut.output_enable_X_SB.value = 1
    dut.connect_SB_DB.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_DB.value == 0x42, f"DB should see X through SB/DB, got {dut.databus_DB.value}"
    assert dut.databus_ADH.value == 0xFF, "ADH isn't connected"

    dut.connect_SB_ADH.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_ADH.value == 0x42, f"ADH should see X through SB/ADH, got {dut.databus_ADH.value}"

    dut.output_enable_X_SB.value = 0
    await Timer(1, unit="ns")
    for name in BUSES[:3]:
        assert getattr(dut, name).value == 0xFF, f"{name} should be precharged once X releases SB"

    # The pass MOSFETs are bidirectional: the data latch drives DB, and X
    # loads it from SB
    dut.data_in.value = 0x99
    await Timer(1, unit="ns")
    await pulse(dut.phi2)
    dut.connect_SB_ADH.value = 0
    dut.output_enable_DL_DB.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_SB.value == 0x99
    await pulse(dut.load_SB_X)
    dut.output_enable_DL_DB.value = 0
    dut.connect_SB_DB.value = 0
    dut.output_enable_X_SB.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_SB.value == 0x99


@cocotb.test()
async def test_reset_vector_address(dut: "DUT"):
    """With ADH precharged and 0/ADL0, 0/ADL1 pulling ADL low, the address
    registers load the reset vector, 0xFFFC."""
    await reset(dut)
    dut.clear_0_ADL0.value = 1
    dut.clear_0_ADL1.value = 1
    dut.load_ADH_ABH.value = 1
    dut.load_ADL_ABL.value = 1
    await Timer(1, unit="ns")
    await pulse(dut.phi1)
    assert dut.address.value == 0xFFFC, f"Expected address 0xFFFC, got {dut.address.value}"


@cocotb.test()
async def test_zero_page_address(dut: "DUT"):
    """0/ADH0 and 0/ADH(1-7) pull ADH to zero while the data latch drives ADL,
    addressing the zero page."""
    await reset(dut)
    dut.data_in.value = 0x34
    await Timer(1, unit="ns")
    await pulse(dut.phi2)

    dut.output_enable_DL_ADL.value = 1
    dut.clear_0_ADH0.value = 1
    dut.clear_0_ADH_1_7.value = 1
    dut.load_ADH_ABH.value = 1
    dut.load_ADL_ABL.value = 1
    await Timer(1, unit="ns")
    await pulse(dut.phi1)
    assert dut.address.value == 0x0034, f"Expected address 0x0034, got {dut.address.value}"


@cocotb.test()
async def test_wired_and(dut: "DUT"):
    """Two registers driving the same bus read their wired-AND, as on the real
    chip's precharged buses (SBX puts A and X on SB at once). A driver from
    outside the datapath ANDs in too."""
    await reset(dut)
    await load_from_sb(dut, dut.load_SB_AC, 0xF0)
    await load_from_sb(dut, dut.load_SB_X, 0x3C)

    dut.output_enable_AC_SB.value = 1
    dut.output_enable_X_SB.value = 1
    await Timer(1, unit="ns")
    assert dut.databus_SB.value == 0x30, f"Expected A AND X on SB, got {dut.databus_SB.value}"

    dut.drive_SB.value = 0x1F
    await Timer(1, unit="ns")
    assert dut.databus_SB.value == 0x10, f"Expected A AND X AND drive_SB, got {dut.databus_SB.value}"

    dut.drive_SB.value = UNDRIVEN
    dut.output_enable_AC_SB.value = 0
    dut.output_enable_X_SB.value = 0
    await Timer(1, unit="ns")
    assert dut.databus_SB.value == 0xFF, "SB should be precharged again"
