# USB Host {#UsbHost}

A primitive, low speed USB host for gamepads. It's hardcoded to work with my
SNES clone controller, it'll probably work with other USB controllers but I
guarantee nothing. Wired into US2, you'll need an OTG adaptor to use it with
most gamepads. It just fakes the HID protocol, sending the expected frames but
not really doing much with the responses.

## Entities

- @ref usb_host
- @ref usb_transmitter
- @ref usb_receiver
- @ref gamepad_report
- @ref usb_definitions: package that holds the bit rate, the PIDs and the CRCs.
