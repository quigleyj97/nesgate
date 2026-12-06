# Video Output {#Video}

A video output core. This is adapted from an earlier VHDL project of mine, and
implements HDMI-compatible GPDI video output.

## Entities

- @ref hdmi_controller sends HDMI: the DVI controller's video, plus Data
  Islands in the blanking that carry stereo audio and describe the video and
  audio streams. It's what the ULX3S target uses.
- @ref dvi_controller sends plain DVI: one encoder per channel, and a
  serializer for all 3. It says which pixel it wants next (`x`, `y`), takes
  its color, and outputs two bits per lane per shift clock for the target's DDR
  output registers. A few sinks (DVI monitors through an adapter) don't
  expect HDMI's extras.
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

The HDMI controller adds:

- @ref terc4_encoder encodes 4 bits of a Data Island into a TERC4 character.
- @ref packet_assembler spreads a packet over its 32 characters: the header
  on channel 0, the four subpackets on channels 1 and 2, each with its BCH
  parity.
- @ref packet_scheduler chooses each packet: audio samples whenever there
  are any waiting, then Audio Clock Regeneration, then the AVI and Audio
  InfoFrames once a frame, otherwise null packets.
- @ref audio_sampler brings the audio levels into the pixel clock domain,
  and makes samples of them at the sample rate, each the average of the
  level over a sample period.

## Signal

Each pixel clock, the controller sends one character per channel. On visible
pixels, those are the pixel's color. During blanking, they're control
characters: channel 0 carries HSYNC as C0 and VSYNC as C1, and channels 1 and
2 send C0 = C1 = 0. Control characters also reset the encoders' disparity.

HDMI (section 5.2 of the HDMI 1.4 specification) adds to this:

- **Preambles.** The last 8 control characters before a data period say
  what comes next, in channels 1 and 2's control bits (`CTL0`-`CTL3`): `1,
  0, 0, 0` for video, `1, 0, 1, 0` for a Data Island. They're 0 in the rest
  of the control period.
- **Guard bands.** Two characters start each data period: the Video Leading
  Guard Band before the visible pixels, and the Data Island Leading and
  Trailing Guard Bands around the packets.
- **Data Islands**, in the blanking, carry packets of 32 characters each,
  as TERC4 characters (4 bits each): the header goes on channel 0, along with
  HSYNC and VSYNC, and the subpackets on channels 1 and 2. Every header and
  subpacket has BCH parity, so the sink can correct an error.

The HDMI controller puts one Data Island of two packets in every line's
horizontal blanking, visible or not: enough for an Audio Sample packet of up
to 4 samples, and another packet, each line. Its source file has the line's
layout. At 640x480, 25 MHz and 48 kHz, a line lasts 800 pixels and a sample
period 520 5/6, so each line's Audio Sample packet carries one or two
samples.

Its packets are:

- **Audio Sample** (layout 0: two channels, up to 4 samples): 16-bit
  samples as IEC 60958 frames, with channel status saying they're PCM at the
  sample rate.
- **Audio Clock Regeneration**: N and CTS, from which the sink makes the
  audio clock (128 times the sample rate) from the TMDS clock: `N /
  CTS` times it. One goes out every `N / 128` samples (1000 a second at 48
  kHz).
- **AVI InfoFrame** (version 2): the format's Video Identification Code and
  aspect ratio, RGB, and no scan information.
- **Audio InfoFrame** (version 1): two channels, front left and right, and
  "refer to stream header" for the coding, sample rate and size, which the
  sink reads from the samples' channel status.
- **Null**, when there's nothing else to send.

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

The HDMI entities' testbenches check against the HDMI 1.4 specification,
through `hdmi.py`: its TERC4 table, guard bands and preambles, BCH codes,
packet layout, the packets themselves, and IEC 60958's channel status.

- `verify_terc4_encoder.py` encodes every 4-bit word, and the guard bands.
- `verify_packet_assembler.py` assembles null packets and random ones, back
  to back and with gaps between them, and reads each one back with its
  parity, as a sink would. It also starts a packet that gets interrupted,
  and checks the next one doesn't keep its parity.
- `verify_packet_scheduler.py` checks each kind of packet, how often the
  Audio Clock Regeneration and InfoFrames go out, the samples in order over
  several channel status blocks, and the packets' priority. It runs at 48
  kHz and at 32 kHz with a 16:9 VIC.
- `verify_audio_sampler.py` checks the sample rate, that a steady level
  comes through exactly, and that each sample is the average of a ramp over
  its window, with the audio clock faster and slower than the pixel clock.
  It runs at the ULX3S target's rates and at a small ratio.
- `verify_hdmi_controller.py` builds the controller with a small frame and
  fast audio, and checks a dozen frames as a sink would see them, without
  knowing where the controller puts things: the periods, preambles and
  guard bands in order, the control periods' lengths, the sync levels, the
  video, every packet's parity and contents, and that the packets follow the
  delivery rules (every sample in order, within a line and a sample period
  of being made; the regeneration packets' rate; both InfoFrames in every
  two frames).

The ULX3S target isn't simulated by the testbenches, since it needs the
ECP5's PLL and DDR registers.

## Not implemented

- HDMI's other packets: the Source Product Description InfoFrame, compressed
  audio, more than two channels, and sample rates other than the ones the
  generics set up.
- The rest of the GPDI port: hot plug detect (`gpdi_hpd`), the DDC bus for
  reading the display's EDID (`gpdi_sda`, `gpdi_scl`), and CEC.
- Pixel repetition and interlaced formats. The timing generator only counts
  progressive frames.
