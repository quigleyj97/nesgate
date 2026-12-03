# Subunit organization {#MOS6502_code_organization}

![Block diagram of everything currently implemented](./implemented.drawio.svg)

- [x] @ref mos_6502 - the whole CPU, wiring the decoder, ALU and datapath
  together. `verify_mos_6502.py` tests it end to end, running programs, and
  compares it with the Visual6502 netlist, node by node (`netlist.py`).
- [~] @subpage MOS6502_ALU
    - [x] @ref mos_6502_alu
    - [x] @ref adder_hold_register
    - [x] @ref a_input_register
    - [x] @ref b_input_register
    - [ ] (todo) BCD Corrector
- [x] @subpage MOS6502_Instruction_Decoder
    - [x] @ref predecode_register
    - [x] @ref predecode_logic
    - [x] @ref instruction_register
    - [x] @ref timing_generator - T0-T7 timing generation logic
    - [x] @ref decoder_rom - the 130-line instruction decoder ROM
    - [x] @ref interrupt_controller - NMI, IRQ and reset handling, and the BRK sequence
    - [x] @ref ready_controller - ready, WR, ReadyPhi1 and PRDY
    - [x] @ref random_logic_controller - the random logic and dispatcher: every control command, instruction completion, PC increment, opcode fetch and branches
- [x] @ref MOS_6502_PC_Registers
    - [x] @ref program_counter_low - PCLS, PCL and increment logic
    - [x] @ref program_counter_high - PCHS, PCH and increment logic
- [~] @subpage MOS_6502_Datapath
    - [x] @ref index_register - X and Y index registers
    - [x] @ref accumulator
    - [~] @ref mos_6502_datapath
    - [x] Address Bus registers
    - [x] @ref stack_pointer
    - [x] @ref bus_multiplexer - precharge, open drain and pass MOSFETs
    - [x] @ref status_register
    - [x] @ref data_input_latch
    - [x] @ref data_output_latch
