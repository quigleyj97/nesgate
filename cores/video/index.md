# Video Output {#Video}

A video output core. This is adapted from an earlier VHDL project of mine, and
implements HDMI-compatible GPDI video output.

## Entities

- @ref dvi_controller wires everything together: one encoder and one serializer
  per channel (blue on channel 0, green on 1, red on 2), and a divider that
  makes the TMDS clock from the bit clock.
- @ref tmds_encoder encodes a byte of video data, or two control bits, into a
  10-bit character, following the DVI 1.0 specification's algorithm. It keeps
  the running disparity (`Cnt`, ones minus zeros sent) that decides when to
  invert a character to keep the line DC balanced.
- @ref tmds_serializer sends a character a bit per bit clock, bit 0 first,
  on a differential pair.
- @ref bit_counter counts the ones in a vector, which the encoder needs twice
  per character.

## Clocks and timing

There are two clocks:

- The **bit clock**, one cycle per bit on the wire. It's the controller's and
  the serializers' only clock.
- The **TMDS clock**, one cycle per character: the bit clock divided by 10,
  which is also the pixel clock. The controller makes it with a counter, and
  it clocks the encoders.

The serializers frame characters by counting bit clocks from configuration:
character `j` goes out on rising edges `10j + 1` to `10j + 10`. The TMDS clock
rises on edge `10j + 5`, when the encoders sample `video_data`, and the
serializers latch the encoded characters on the next character's first edge,
so a pixel reaches the wire 6 bit clocks after it's sampled.

## Testing

The testbenches check against the DVI 1.0 specification, through a Python
model of its TMDS code (`tmds.py`: the encoding flowchart, the control
tokens, and the decoder):

- `verify_tmds_encoder.py` encodes every byte from every disparity the encoder
  can reach (`Cnt` from -8 to 8), and checks the disparity each character
  leaves behind by sending a probe sequence whose characters differ for every
  disparity. It also checks the four control tokens, and that a control
  period resets the disparity.
- `verify_tmds_serializer.py` sends random characters, changing the input
  right after each is latched, and checks they come out whole, bit 0 first,
  with the two lines of the pair complementary.
- `verify_dvi_controller.py` deserializes all three channels and checks each
  character against the spec's encoding of that channel's colour.
- `verify_bit_counter.py` counts the ones in every byte.

## Not implemented

- Blanking, sync and control periods. The controller sends video data on
  every character, with its encoders' control bits tied low, so it never
  sends HSYNC or VSYNC (channel 0's control bits). Its `x` and `y` outputs,
  meant for the position of the next pixel, aren't driven.
- The TMDS clock pair, which sends the pixel clock on the fourth pair.
- Running on the FPGA. At 640x480 the bit clock is about 250 MHz, too fast
  for the ECP5's fabric, which usually means a PLL and DDR output primitives.
  The TMDS clock is also made in logic, which works in simulation but skews
  on an FPGA.
- HDMI's data islands (audio and InfoFrames).
