# ULX3S and Pico bench

This is a two-board test for checkpoint 10. The ULX3S holds a single FPGA configuration. A Raspberry Pi Pico loads three different V2 programs through the chip's slow host port and drives the external wire protocol with a PIO state machine. Only the host bridge, reset circuit, pin connections and FPGA memory adapter are specific to this build.

## Evidence and scope

The target is a ULX3S v2.x.x or v3.0.x with an ECP5-85F, CABGA381, speed grade 6. The build uses all 13 assigned pins and the native **25 MHz** oscillator. The local seed-1 route gave an internal estimate of 41.28 MHz with 9,806 combinational cells, 2,423 flip-flops and six block RAMs. This differs from the earlier bare-core fit because unused ports are tied off and the tool can simplify their logic. The pin locations are fixed. External setup, hold and cable delays have no board-specific constraints.

The Icarus bench drives the actual wrapper, FPGA RAM adapter and chip RTL, with simulated SPI and peer signals. It checks each captured byte using the Pico's decoder. It also injects short and long SPI transfers, asserts reset during a driven reply and requires a fresh load to work. It does not simulate a Pico processor or run the placed FPGA circuit. There is no physical board measurement yet. At this clock a three-cycle digital reaction is 120 ns. The Pico waits a full microsecond between the last request edge and the first reply capture. A successful Pico run tests interoperability. It does not measure minimum latency. The 48 MHz USB monitor is not used.

## Build

Use the CAD tools in [the CI setup](../.github/setup-cad.sh) on PATH from the repository root.

```sh
make board-test
make board
```

The first command simulates four relative start phases. The second includes the simulation and runs Yosys, nextpnr-ecp5 and ecppack. Files are in `build/ulx3s`. A successful build produces `ulx3s.bit`, `route.json`, `pico.py`, `bench_data.py` and `decode.py`. No command in this build accesses a board or writes flash.

## Wiring

Check the board revision and the [ULX3S constraints](https://github.com/emard/ulx3s/blob/master/doc/constraints/ulx3s_v20.lpf) against the [header manual](https://github.com/emard/ulx3s/blob/master/doc/MANUAL.md). Use the J1 signal labels and the Pico GPIO numbers below. Wire with both boards unpowered. Use short 3.3 V logic connections and a common ground. Power each board through its own USB connector. Leave the power rails unconnected between boards.

| Pico GPIO | ULX3S J1 | Direction seen by Pico | Signal |
|---|---|---|---|
| GP2 | GP0 | Out | Host SPI clock |
| GP3 | GN0 | Out | MOSI |
| GP4 | GP1 | In | MISO |
| GP5 | GN1 | Out | Host chip select, active low |
| GP6 | GP2 | Out | Reset, active low |
| GP7 | GN2 | Out | Request data |
| GP8 | GP3 | Out | Peer clock, idle high |
| GP9 | GN3 | Out | Peer select, active high |
| GP10 | GP4 | In | Reply, high impedance outside the response |
| GP11 | GN4 | In | Copy of the V2 reply enable |
| GND | GND | Common | Reference |

Load the bitstream into volatile FPGA configuration memory using a programmer configured for the board. Run `pico.py` with `bench_data.py` and `decode.py` on an RP2040 Pico running [MicroPython with rp2](https://docs.micropython.org/en/latest/library/rp2.html). The program uses SPI0 and PIO state machine 0. Reset is asserted on exit, including on an exception. LED0 means the host bridge is ready while running. LED1 latches a malformed host frame until reset.

The host sends exactly eight bits per active-low select, SPI mode 0, MSB first at 500 kHz. Each returned byte reflects the preceding V2 read. The controller queries status twice and requires 0x03. The four peer wires are separate. At 1 MHz the Pico sends seven bits and receives eight, checking enable during all 15 samples and once after release. The generated vectors store the first bit on the wire in bit zero.

Expected runs are 13 signed position frames, 128 firmware XOR frames and six MSB-first carry frames. Save the Pico output and a simultaneous capture of command, peer clock, select, reply and enable before reporting a hardware pass. Use an external pull or a separate high-impedance measurement to check electrical release. The enable monitor alone observes the digital request to drive.
