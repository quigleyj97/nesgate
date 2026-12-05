# Ricoh 2A03 Core {#Ricoh2A03}

This core implements the Ricoh 2A03, the CPU of the NES and Famicom. It's a
@ref mos_6502 with its decimal mode cut out of the masks, so @ref ricoh_2a03
instantiates the 6502 with `decimal_mode` set to `false` and passes its pins
straight through. Unlike the bare 6502, it takes the main clock, `CLK`, and
divides it into the CPU's phases itself (@ref cpu_clock).

## Subpages

@subpage Ricoh_2A03_clocks
@subpage Ricoh_2A03_Signals

## Subunits

The 2A03 consists of several subunits beyond embedding the 6502 core, including
the APU, DMA controller, and a test region.

- [x] @ref ricoh_2a03
  - [x] @ref cpu_clock
  - [x] @subpage Ricoh2A03_APU
    - [x] @ref aclk_generator
    - [x] @ref apu_counter
    - [x] @ref length_counter
    - [x] @ref frame_counter
    - [x] @ref length_decoder
    - [x] @ref square_channel
    - [x] @ref triangle_channel
    - [x] @ref noise_channel
    - [x] @ref envelope_unit
    - [x] @ref dpcm_channel
  - [x] @subpage Ricoh2A03_DMA
    - [x] @ref dma_buffer
    - [x] @ref sprite_dma
    - [x] @ref address_multiplexer
  - [x] @subpage Ricoh2A03_Registers
    - [x] @ref debug_registers
    - [x] @ref io_ports
    - [x] @ref register_decoder

## Caveats

The APU does _not_ implement an internal DAC, diverging from chip behavior. This
is because FPGAs approach this differently, depending on the chip, board, and
intended output format (NTSC/PAL composite, GPDI video, GPDI plus audio, etc).

Additionally, changes specific to the PAL 2A07 are not yet implemented.
