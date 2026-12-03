# Video Output {#Video}

A video output core. This is adapted from an earlier VHDL project of mine, and
implements HDMI-compatible GPDI video output.

## Entities

- @ref dvi_controller wires everything together: one encoder per channel, and
  a serializer for all 3. It says which pixel it wants next (`x`, `y`), takes
  its color, and outputs two bits per lane per shift clock for the target's DDR 
  output registers.
- @ref video_timing counts out the frame: the pixel position, HSYNC, VSYNC
  and the data enable. Its generics describe the frame, and default to 640x480p.
- @ref tmds_encoder encodes a byte of video data, or two control bits, into a
  10-bit character, following the DVI 1.0 specification's algorithm. It keeps
  the running disparity (`Cnt`, ones minus zeros sent) that decides when to
  invert a character to keep the line DC balanced.
- @ref tmds_serializer shifts the three channels' characters out, along with
  the TMDS clock, two bits per shift clock.
- @ref bit_counter counts the ones in a vector, which the encoder needs twice
  per character.

## Signal

Each pixel clock, the controller sends one character per channel. On visible
pixels, those are the pixel's color. During blanking, they're control
characters: channel 0 carries HSYNC as C0 and VSYNC as C1, and channels 1 and
2 send C0 = C1 = 0. Control characters also reset the encoders' disparity.

## Clocks and timing

There are two clocks:

- The **pixel clock**, one cycle per pixel and per character. The timing
  generator and the encoders run on it.
- The **shift clock**, five times as fast. The serializer runs on it, and
  sends two bits per cycle, one on each edge, through a DDR output register
  (the ECP5's `ODDRX1F`). So the bit rate is ten times the pixel clock (250
  Mbit/s for 640x480 at 25 MHz) without running logic at that speed.

The serializer works out where characters start using a register on the
pixel clock toggles every cycle, the shift clock domain synchronizes it, and
the serializer loads the next characters when it changes. That's 2 to 3 shift
clocks after the pixel clock edge, depending on the phase between the clocks,
so the characters (registered by the encoders on that edge) are stable when
they're loaded. This is how [hdl-util/hdmi](https://github.com/hdl-util/hdmi)'s
vendor-neutral serializer does it.

The pipeline, with the clocks' rising edges aligned:

1. Pixel clock cycle `k` shows pixel (`x`, `y`). Its color goes on
   `video_data` during the cycle.
2. The encoders latch the colour, the sync levels and the data enable on the
   rising edge that ends the cycle.
3. The characters go out on `lane_bits` from the third shift clock edge after
   that edge, and the DDR register sends each pair on the shift clock edge
   after that.

## Testing

The testbenches check against the DVI 1.0 specification, through a Python
model of its TMDS code (`tmds.py`: the encoding flowchart, the control
tokens, the decoder, and a deserializer for the serializer's output), and
against CEA-861's frame timing (`timing.py`):

- `verify_tmds_encoder.py` encodes every byte from every disparity the
  encoding can reach (`Cnt` from -8 to 8), and checks the disparity each
  character leaves behind by sending a probe sequence whose characters
  differ for every disparity. It also checks the four control tokens, and
  that a control period resets the disparity.
- `verify_tmds_serializer.py` sends random characters, changing them on every
  pixel clock edge, and checks they come out whole and in order, bit 0
  first, with the clock lane in step. It runs once with the clocks' edges
  aligned, checking the latency above, and once with the pixel clock halfway
  between two shift clock edges.
- `verify_video_timing.py` records a whole frame, pixel by pixel. It checks
  the counters, the data enable, HSYNC's position and width, and VSYNC the
  way CEA-861 defines it for progressive formats: its edges coincide with
  HSYNC's leading edge, it lasts `v_sync` lines, and the front and back
  porches are `v_front_porch` and `v_back_porch` whole lines, counting lines
  from HSYNC's leading edge. It runs at 640x480p and with a small frame with
  positive sync.
- `verify_dvi_controller.py` builds the controller with the small frame,
  drives a random colour every pixel, and checks three whole frames of
  characters on every channel: the spec's encoding on visible pixels and the
  control tokens with the sync levels during blanking, with the clock lane
  in step.
- `verify_bit_counter.py` counts the ones in every byte.

The test pattern target isn't simulated by the testbenches, since it needs
the ECP5's PLL and DDR registers.

## Not implemented

- HDMI's extras: preambles, guard bands and data islands, which carry audio
  and InfoFrames (such as the AVI InfoFrame describing the format). Without
  them the signal is plain DVI, which HDMI sinks accept, but it can't carry
  audio. hdl-util/hdmi implements them, in `packet_assembler.sv`,
  `packet_picker.sv` and the TERC4 and guard band codes in `tmds_channel.sv`.
- The rest of the GPDI port: hot plug detect (`gpdi_hpd`), the DDC bus for
  reading the display's EDID (`gpdi_sda`, `gpdi_scl`), and CEC.
- Pixel repetition and interlaced formats. The timing generator only counts
  progressive frames.
