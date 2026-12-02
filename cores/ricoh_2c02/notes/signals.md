# Signals {#Ricoh_2C02_Signals}

The 2C02 has a number of internal signals to control timing of various parts of
the pixel pipeline- CHR reads, nametable lookups, OAM, sprite rendering, etc.

## Pins and buses

### RESET signal {#Ricoh_2C02_Signal_RES}

The /RES pin, inverted. Resets the H/V counters, stops the pixel clock (with
PCLK high) and the video phase shifter, and sets the reset flip-flop.

### RC: Register clear {#Ricoh_2C02_Signal_RC}

register clear, the reset flip-flop's output (or
  RES itself). Set by RES, cleared by RESCL at the start of the pre-render
  line; powers up set. Holds $PPUCTRL, $PPUMASK, the scroll registers, the write
  toggle and the read buffer clear, so writes are ignored until the
  pre-render line (NESdev "PPU power up state").

### Internal data bus {#Ricoh_2C02_DB}

The PPU has an internal data bus for interfacing with the CPU and OAM. Certain
signals are also plumbed via this bus, like sprite overflow, VBlank, sprite 0
hit, palette RAM, etc. This bus uses AND to resolve driver conflicts, mirroring
the behavior of NMOS.

### Object bus {#Ricoh_2C02_OB}

Bus port for OAM data

### PPU Data bus {#Ricoh_2C02_PD}

The CHR ROM bus, exposed via the PD pins.

### EXT pins {#Ricoh_2C02_Signal_EXT_IN}

The external input pins, used in some PPU variants for accepting external
input. Not possible to enable on retail consoles, but used in some arcade
variants.

## Timing generator and register signals

@subpage Ricoh_2C02_Timing

## Sprite signals

@subpage Ricoh_2C02_Sprite_Signals

## Data signals

@subpage Ricoh_2C02_Data_Signals

## Video signals

@subpage Ricoh_2C02_Video_Signals