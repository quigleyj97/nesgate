# Nesgate Targets {#Nesgate_Targets}

## Officially supported

Right now only one board is supported, and only 1 specific variant of that board
(although more are likely to work with minor tweaks). I am focusing only on 
boards and chips that are supported by open source tooling, so I'm not likely to
support UltraScale+ or Altera anytime soon. 🙂

### ULX3S

Nesgate supports the ULX3S from Radiona labs:

https://radiona.org/ulx3s/

This is a small but featureful dev board with support for GPDI, primitive audio,
USB, SDRAM, plenty of GPIO, convenient fire buttons that map neatly to the NES
controller, even an ESP32!

The variant officially supported is the ECP5 85F, but nextpnr shows that I am
using less than a quarter of the die so far. That means the cheaper 45F and 25F
variants are likely also supported, but I haven't tested them.

A USB gamepad on the US2 port (through an OTG adapter) is controller 1, as well
as the buttons: see @ref UsbHost.

## Possible future support

I'm open to supporting other boards. ice40 would be a challenge, given it's
reduced LUT size, but perhaps with a simplified implementation it can work. I
am also interested in adding support for Xilinx 7-series chips