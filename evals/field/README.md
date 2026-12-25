# Judges that we did not write

[sigrok](https://sigrok.org) is a free logic analyser project. It has about 130 protocol decoders and over 1,000 recordings of real devices.
Neither Claude nor Astra wrote any of it, so it cannot share our mistakes.

| Program | What it does |
|---|---|
| `srd.py` | Runs sigrok's decoders in plain Python and repeats the results that sigrok publishes with them: **522 of 522**, for 25 decoders |
| `sent.py` | The chip sends, sigrok reads: the ten protocols of `evals/real`, **67 of 67** cases |
| `more.py` | The same for twelve more protocols, **52 of 52** cases. The programs are in `programs/` |
| `heard.py` | The chip listens to **recordings of real devices**, and sigrok says what it should have heard: 21 programs, 39 pieces. They are in `listeners/` |

sigrok must read exactly the right data, with no warning. Level: **model**, and with `--chip` also the **Verilog**, which must do the same on every clock.

## Twelve more protocols that the chip sends

LIN, Modbus RTU, JTAG, MDIO, I2S, Wiegand, RC-5, Sony's SIRC, HDMI-CEC, EM4100, USB low speed and USB Power Delivery. With the ten before that makes 22.
All were written after the Verilog was frozen, and nothing in the chip was changed for them. The chip itself works out every checksum, parity bit and stuffed bit, up to the CRC-32 of USB Power Delivery.

Ten of the twelve programs were right when sigrok first saw the whole signal. Two were not, and were changed: Wiegand drove its wires high instead of letting a resistor do it, and
EM4100 had ones and zeros the wrong way round, and began without the zero that ends the round before. Claude wrote both the programs and the lines that sigrok must show, so here the judge is sigrok's decoder, not a second person.
`python3 -m evals.tests.test_more` plants 40 mistakes in the programs. All must be refused, and all are.

That was not so at first, and the way there is the useful part:

1. Of the first 30 mistakes, four got through. sigrok did not mind a LIN break that was too short, nor bits 5.6 % too long. The other two were planted where they change nothing. So `more.py` now measures every pulse.
2. Codex Desktop then built signals in which every pulse is right by itself, and the whole is wrong: bits on the two Wiegand wires at the same moment, an end of a USB packet of any length, a clock pulse of one tick,
   too little silence behind a Modbus message. So each protocol now also has a function `together`.
3. The same review found a real mistake in our I2S program. Word select changed 5 clocks before the clock rises, and the standard wants at least 6.4. sigrok had read it without complaint. Now it is 8.

Codex Desktop's own test, `review/assurance/field_timing.py`, has its own limits. It accepts 35 right signals and refuses 70 wrong ones.

Codex Desktop reviewed this and found a hole: a decoder that is in the middle of a byte when the signal ends says nothing, so a stray pulse there went unnoticed.
Now every wire must rest after the last thing that sigrok read. Exceptions are named in the code with a time limit, such as the last beat of a clock.

## Recordings of real devices

People all over the world recorded these with a logic analyser and gave them to the sigrok project. The chip gets a piece of the signal at its pins, with the timing and the noise of the real thing, and random levels on the pins that are not used.

| What | Who talks |
|---|---|
| UART, MIDI, Modbus | a microcontroller at 115,200 and 921,600 baud, a music keyboard, a flow meter on RS-485 |
| DMX512, DALI, WS281x | two lighting interfaces, lamps that answer, strings of coloured lights |
| CAN | a bus with a Microchip controller |
| NEC, RC-5, SIRC | remote controls for a TV, a video recorder and a Blu-ray player |
| HDMI-CEC | a Sony TV and a Denon amplifier |
| USB low speed, USB Power Delivery | a computer greets a new device. An Apple charger, a ThinkPad and its charger |
| PS/2, 1-Wire | somebody types on a keyboard. A computer looks for devices on a wire |
| SWD, JTAG | debug probes and ARM microcontrollers |
| I2C, SPI, I2S, MDIO | a port expander, a clock, a potentiometer, a display driver at 12 MHz, a Banana Pi, sound, an Ethernet chip |
| EM4100, Wiegand | a key fob and a card at a reader, a card at a door |

A listener may not drive a pin, not even for one clock, and whatever sigrok finds wrong with a recording must be expected by name. Both rules come from Codex Desktop's review.
Only DMX512 needs the second: its breaks have no stop bits, and one of the two lighting interfaces sends breaks of 53 microseconds where the standard asks for 88. The chip does not judge their length.

The host gets bytes and words from the chip. For CAN, EM4100, SIRC and JTAG it still has to find the fields in them, which `told` does in each file.
The programs were written and repaired while looking at these same pieces, so this shows that the chip can do it, not that a first attempt succeeds.

## Getting the files

They are not in this repository: the decoders are under the GPL, and the recordings are large. Put them into `.tools/sigrok`:

| From | Folder | Commit |
|---|---|---|
| `github.com/sigrokproject/libsigrokdecode` | `decoders` (the folder of that name) | `71f451443029322d57376214c330b518efd84f88` |
| `github.com/sigrokproject/sigrok-dumps` | `dumps` (everything) | `0ad13477abc959d37fc9a5acbd23901c371c9c76` |
| `github.com/sigrokproject/sigrok-test` | `test` (everything) | `fc52cda196a4ee9fa536393dacd58eacde1f0754` |

Danica allowed this on the desk (Q-011): only here, only with Python, without the network, and only decoders that have been read.
`decoders.sha256` lists the files that were. `srd.py` refuses any other, and any that has changed.

## What this does not show

- sigrok is more patient than the standards: it checks data, order and checksum, but hardly any times. Those are checked by the judges in `evals/real` for the first ten protocols, and by `more.py` for the other twelve. We chose which rules of each standard to check, so a rule that we overlooked is not checked.
- Its CAN decoder shows the checksum without testing it. `sent.py` computes the right one.
- For USB Power Delivery it also measures the bit rate, and that must be within the standard. It does not miss a stuffed zero at the very end of a USB packet, so `programs/usb.py` counts the stuffed zeros.
- A recording has only the samples that were taken, 4 to 24 in a microsecond for the fast ones. Anything shorter is lost, and the slopes of the signal are too. These pieces do not test the analogue side of a pin.
- The wires of `sent.py` and `more.py` are ideal. A wire that nobody has driven yet rests at 0 for sigrok, as with a resistor on a board.
- One simulated 1-Wire device answered 0.02 microseconds later than sigrok allows. It now answers 0.2 earlier. The chip's program is unchanged.
