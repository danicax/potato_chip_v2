# Potato Chip V2 layout experiment

## How it works

The host loads a program into shared instruction and data SRAM. The pin
processor can shift and respond to events or run firmware on scheduled lanes.
The accompanying variant.json identifies this physical experiment.

## How to test

Reset, load a complete image, then start. Reapply the image after deselection.
Compare the pin enables, driven data and host records against the V2 tests.

## External hardware

Use a host that speaks the loader protocol and an external protocol peer.
Open-drain buses need external pull-ups.
