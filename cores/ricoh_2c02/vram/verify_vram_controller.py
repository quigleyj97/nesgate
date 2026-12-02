"""Tests for the VRAM controller (`vram_controller`).

Every VRAM access takes two dots: ALE, putting the low address byte out to
the external latch, then the data dot with `/RD` or `/WR` low. While
rendering, the controller runs one access every two dots. A `$PPUDATA` access
while blanking runs one access a few dots after the CPU's strobe, then steps
`v` once (TSTEP). Writes and reads in the palette (`$3F00` and up) don't
assert `/WR` and don't output the read buffer, though a palette read still
refills the buffer (NESdev, PPU registers: `PPUDATA`).
"""

from typing import TYPE_CHECKING

import cocotb

from cores.ricoh_2c02.data_reader.fetch_timing import FetchDriver
from cores.ricoh_2c02.ppu_clock import PixelClock

if TYPE_CHECKING:
    from vram_controller import VramController as DUT

PORTS = {"H0_D": "h0_delayed_H0_D", "BLNK": "blank_BLNK"}
OUTPUTS = {
    "ALE": "address_latch_ALE",
    "RD": "read_RD",
    "WR": "write_WR",
    "DB_PAR": "data_to_address_DB_PAR",
    "PD_RB": "data_to_read_buffer_PD_RB",
    "TSTEP": "tile_step_TSTEP",
    "XRB": "disconnect_read_buffer_XRB",
}

Phases = list[dict[str, int]]


async def setup(dut: "DUT") -> FetchDriver:
    clock = PixelClock(dut)
    dut.read_R7.value = 0
    dut.write_W7.value = 0
    dut.h0_delayed_H0_D.value = 0
    dut.blank_BLNK.value = 1
    dut.address_high_PA.value = 0x20
    await clock.start()
    driver = FetchDriver(dut, clock, PORTS)
    driver.rendering = False
    for _ in range(4):
        await driver.dot()
    return driver


async def record(driver: FetchDriver, dots: int, strobe: str | None = None) -> Phases:
    """Run `dots` dots, recording the outputs at the end of every phase. If
    `strobe` is given, it's held through the first dot, as a CPU access."""
    seen: Phases = []

    def monitor(_phase: str, _dot: int):
        seen.append({name: int(getattr(driver.dut, port).value) for name, port in OUTPUTS.items()})

    driver.clock.monitors.append(monitor)
    for dot in range(dots):
        signals = {strobe: 1} if strobe is not None and dot == 0 else None
        await driver.dot(pclk=signals, n_pclk=signals)
    driver.clock.monitors.remove(monitor)
    return seen


def pulses(seen: Phases, name: str) -> list[tuple[int, int]]:
    """Each run of `name` being high, as (first phase, phases long)."""
    runs: list[tuple[int, int]] = []
    for index, phase in enumerate(seen):
        if phase[name]:
            if runs and runs[-1][0] + runs[-1][1] == index:
                runs[-1] = (runs[-1][0], runs[-1][1] + 1)
            else:
                runs.append((index, 1))
    return runs


@cocotb.test()
async def test_rendering_fetches(dut: "DUT"):
    """While rendering, every two dots are an access: ALE during the first
    half of the first dot, then `/RD` through the second dot. `/WR` never goes
    low."""
    driver = await setup(dut)
    driver.rendering = True
    await driver.run_to(0)
    seen = await record(driver, 40)
    for dot in range(2, 40):
        pclk, n_pclk = seen[2 * dot], seen[2 * dot + 1]
        if dot % 2:
            assert pclk["ALE"] and not n_pclk["ALE"], f"Dot {dot}: no ALE"
            assert not pclk["RD"] and not n_pclk["RD"], f"Dot {dot}: RD during ALE"
        else:
            assert pclk["RD"] and n_pclk["RD"], f"Dot {dot}: no RD"
            assert not pclk["ALE"] and not n_pclk["ALE"], f"Dot {dot}: ALE during RD"
        assert not pclk["WR"] and not n_pclk["WR"]


@cocotb.test()
async def test_idle_while_blanking(dut: "DUT"):
    """While blanking with no `$PPUDATA` access, the bus is idle."""
    driver = await setup(dut)
    seen = await record(driver, 50)
    for name in ("ALE", "RD", "WR", "DB_PAR", "PD_RB", "TSTEP"):
        assert not pulses(seen, name), f"{name} while idle"
    assert all(phase["XRB"] for phase in seen), "Read buffer out while idle"


@cocotb.test()
async def test_write(dut: "DUT"):
    """A `$PPUDATA` write: once the CPU's strobe ends, ALE for a dot, then `/WR`
    for a dot with the data on the bus (DB/PAR), then TSTEP once. The read
    buffer stays off the data bus."""
    driver = await setup(dut)
    seen = await record(driver, 10, "write_W7")
    (ale,) = pulses(seen, "ALE")
    (wr,) = pulses(seen, "WR")
    (db_par,) = pulses(seen, "DB_PAR")
    (tstep,) = pulses(seen, "TSTEP")
    assert ale[0] >= 2, "ALE before the write ended"
    assert ale[1] == 2 and wr[1] == 2, "ALE or WR isn't one dot long"
    assert wr == db_par, "WR and DB/PAR differ"
    assert wr[0] == ale[0] + 3, "WR doesn't follow ALE"
    assert tstep[0] > wr[0] and tstep[1] == 2, "TSTEP isn't one dot after WR started"
    assert not pulses(seen, "RD") and not pulses(seen, "PD_RB")
    assert all(phase["XRB"] for phase in seen), "Read buffer out during a write"
    assert ale[0] + 2 * 4 <= len(seen), "The write took too long"


@cocotb.test()
async def test_read(dut: "DUT"):
    """A `$PPUDATA` read: the read buffer drives the data bus during the CPU's
    strobe (XRB low); once the strobe ends, ALE for a dot, then `/RD` for a
    dot, refilling the buffer (PD/RB), and TSTEP once."""
    driver = await setup(dut)
    seen = await record(driver, 10, "read_R7")
    assert not seen[0]["XRB"] and not seen[1]["XRB"], "Read buffer not out during the read"
    assert all(phase["XRB"] for phase in seen[2:]), "Read buffer out after the read"
    (ale,) = pulses(seen, "ALE")
    (rd,) = pulses(seen, "RD")
    (pd_rb,) = pulses(seen, "PD_RB")
    (tstep,) = pulses(seen, "TSTEP")
    assert ale[0] >= 2 and ale[1] == 2 and rd[1] == 2, "ALE or RD isn't one dot long"
    assert rd == pd_rb, "RD and PD/RB differ"
    assert rd[0] > ale[0] + 1, "RD overlaps ALE"
    assert tstep == pd_rb, "TSTEP doesn't step during the read"
    assert not pulses(seen, "WR") and not pulses(seen, "DB_PAR")


@cocotb.test()
async def test_palette(dut: "DUT"):
    """In the palette, a write doesn't assert `/WR`, and a read leaves the
    read buffer off the data bus, but still refills it. Both still step `v`.
    TH/MUX is only high while blanking."""
    driver = await setup(dut)
    dut.address_high_PA.value = 0x3F
    await driver.dot()
    assert dut.palette_access_TH_MUX.value == 1
    seen = await record(driver, 10, "write_W7")
    assert not pulses(seen, "WR"), "WR for a palette write"
    assert len(pulses(seen, "DB_PAR")) == 1 and len(pulses(seen, "TSTEP")) == 1
    seen = await record(driver, 10, "read_R7")
    assert all(phase["XRB"] for phase in seen), "Read buffer out for a palette read"
    assert len(pulses(seen, "PD_RB")) == 1 and len(pulses(seen, "TSTEP")) == 1
    driver.rendering = True
    await driver.dot()
    assert dut.palette_access_TH_MUX.value == 0, "TH/MUX while rendering"
    dut.address_high_PA.value = 0x3E
    driver.rendering = False
    await driver.dot()
    assert dut.palette_access_TH_MUX.value == 0, "TH/MUX below $3F00"


@cocotb.test()
async def test_back_to_back(dut: "DUT"):
    """Writes as close together as consecutive `STA $PPUDATA`s (4 CPU cycles,
    12 dots) each run once. (The flip-flop is cleared by its own delay line,
    so a second strobe within a few dots of the first is lost: NESdev notes
    read-modify-write instructions on `$PPUDATA` misbehave.)"""
    driver = await setup(dut)
    seen: Phases = []
    for _ in range(4):
        seen += await record(driver, 12, "write_W7")
    seen += await record(driver, 10)
    assert len(pulses(seen, "WR")) == 4, "Lost a write"
    assert len(pulses(seen, "TSTEP")) == 4, "Lost a step"
