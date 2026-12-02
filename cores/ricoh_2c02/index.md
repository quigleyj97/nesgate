# Ricoh 2C02 Core {#Ricoh2C02}

Reference: @ref ricoh_2c02

## Subpages

- @subpage Ricoh_2C02_clocks
- @subpage Ricoh_2C02_Signals

## Subunits

- [x] @ref ricoh_2c02
- [x] @subpage Ricoh2C02_Timing
    - [x] @ref pixel_clock
    - [x] @ref hv_counter
    - [x] @ref hv_decoder
    - [x] @ref ppu_timing_generator
    - [x] @ref frame_timing
    - [x] @ref vblank_interrupt
- [x] @subpage Ricoh2C02_Registers
    - [x] @ref ppu_register_decoder
    - [x] @ref control_registers
    - [x] @ref clipper
- [x] @subpage Ricoh2C02_Sprites
    - [x] @ref oam
    - [x] @ref sprite_comparator
    - [x] @ref sprite_evaluation
    - [x] @ref sprite_lane
    - [x] @ref object_fifo
    - [x] @ref sprite_unit
- [x] @subpage Ricoh2C02_DataReader
    - [x] @ref scroll_registers
    - [x] @ref tile_counters
    - [x] @ref pattern_address_register
    - [x] @ref ppu_address_multiplexer
    - [x] @ref background_color
- [x] @subpage Ricoh2C02_VRAM
    - [x] @ref vram_controller
    - [x] @ref read_buffer
- [x] @subpage Ricoh2C02_Video
    - [x] @ref picture_multiplexer
    - [x] @ref sprite_zero_hit
    - [x] @ref color_ram
    - [x] @ref video_generator

## Documentation

To-do:
- [ ] Data reader
  - [ ] pattern_address_register
  - [ ] ppu_address_multiplexer
- [ ] Sprites
  - [ ] oam
  - [ ] object_fifo
  - [ ] sprite_comparator
  - [ ] sprite_evaluation
  - [ ] sprite_lane
  - [ ] sprite_unit
- [ ] Video
  - [ ] color_ram
  - [ ] picture_multiplexer
  - [ ] sprite_zero_hit
  - [ ] video_generator
- [ ] VRAM
  - [ ] read_buffer
  - [ ] vram_controller

## Not implemented

- [ ] Video DAC
- [ ] OAM decay
- [ ] PPU poweron state

## References

[1]: The NESdev Wiki's PPU pages, for the documented behaviour the
testbenches check against: https://www.nesdev.org/wiki/PPU

[2]: Visual 2C02: http://www.qmtpro.com/~nes/chipimages/visual2c02/
