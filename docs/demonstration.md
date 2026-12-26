# One chip, two deadlines

A position controller expects a reply four clocks after the command. A passive monitor has to sample a pair of pins every 32 clocks, stay centered as their clock drifts and report packets without gaps. The [combined image](../v2/position.py) runs both on the same registered G3 hardware. The controller has a tight response deadline. The monitor has work that cannot pause while the reply goes out.

| UIO | Combined image |
|---|---|
| 0, 1 | Digital D− and D+ from an external receiver. Idle J is 1, 0. Both pins are inputs only. |
| 2, 3, 4 | Displacement data, idle-high clock and active-high select |
| 5 | Push-pull position reply, released outside the response |
| 6 | Unused |
| 7 | Host data select in the synchronous test |

Run `make position monitor` to produce [the position register](../examples/position.json), the monitor and the combined image under `build/position` and `build/usb`. Load the 446-byte combined image through the [normal host port](../chip/MANUAL.md#the-host). Reset, begin a fresh load, send the whole image and issue START. Leave the serial controller deselected for at least 12 clocks. Keep the monitor bus idle until both lanes are waiting. The test polls the record port every clock and reads all status bytes at the end. If a group reports lost records, late issue or a firmware fault, discard the capture. The host in this test is fast and synchronous.

## The post-freeze exercise

Claude Code chose a signed position register from four proposed custom exercises using the first byte of the routed netlist hash. It supplied the framing, literal outputs and interruption cases. We [committed them before implementing the trial](https://github.com/danicax/potato_chip_v2/commit/1009ef30e6e8e50684a44b8de3af571796013e97). Claude had seen the RTL. This is a constrained exercise with a known design, and it provides no statistical estimate of success on randomly selected standards.

The command is a seven-bit two’s-complement delta, LSB first. Both endpoints sample falling edges. The sign bit selects a transform. For a negative displacement the rule sets bit seven before the eight-bit addition. The result updates the accumulator and feeds the reply shifter. This is why 0x7E means −2 and 0x00 reads the position. The first response bit must already be stable at clock three. Subsequent bits have eight clocks each.

There are 256 positions and 128 commands. Treat each position as a vertex and each command as a directed edge to the next position. Every vertex has the same number of incoming and outgoing edges. An Euler circuit visits all 32,768 transitions in 4,358,218 chip clocks without a reload. It exposes stale state that resetting between cases would hide. The pin judge checks every reply, ownership, first-bit latency, setup and release. The judge compares the complete eight-bit enable mask on every clock, including boot and gaps. In these eight-clock bit cells the registered driver releases seven clocks after the final capture.

We also hold select through 16 extra falling edges carrying ones. A second command would decrement the position. The driver must stay off and a zero read must still return 0x89. Deselecting after six command bits must also leave 0x89 intact. When we send +1 and cut the reply after three bits, those bits must be 0, 1, 0 in order, the pin must release and the next read must return 0x8A. [Mutation tests](../tests/test_timed_monitor.py) inject stray enables and corrupt the interrupted reply and readback to check the judge.

## Testing interference

The [RTL replay](../evidence/position.json) shifts the start by 0 through 31 clocks relative to the monitor. At each offset the first USB transaction uses nominal timing. The next four cover both ±1.5% rate offsets at both signs of one-clock line skew, with up to one clock of jitter per edge. We replay exactly the same inputs in three configurations.

1. A foreground-only image processes 192 requests. We align output enables and driven samples at RUN to account for the different load length.
2. A second run holds select inactive while the monitor decodes five IN, DATA0 and ACK sequences. All reply drivers must remain off.
3. The combined run must match both controls at once. We compare each foreground pin sample and every host read byte, including idle cycles, record source and timestamp. The independent packet oracle also checks data and measured SE0 intervals.

The 32 offsets replay the same 15 waveforms with a fixed jitter seed. A [separate check](../tests/test_timed_monitor.py) counts rising edges of the reply enable against the external D− start edge and first both-low sample. Of 6,144 launches, 5,027 occur inside that interval. The other 1,117 include packet endings, idle gaps and the end of the run. All 6,144 must meet the three-clock deadline.

The interruption and surplus-clock tests use the foreground image by itself. The abort flag is sticky. To check each cut independently we also boot fresh for each possible incomplete request (one through six bits) and incomplete reply (one through seven bits). In each case we check the transition from 0x03 to 0x43 and read the position back.

A four-lane ADD program with the rule disabled serves as a latency control on positive increments. Three of its four phases miss the three-clock target. It uses a longer permitted capture gap so the entire reply can be graded. The [V1 comparison](../evidence/baseline.json) is a separate matched XOR and strobe experiment.

## Passive USB low-speed monitor

At 48 MHz, a nominal 1.5 Mbit/s signal spans 32 clocks per symbol. The [firmware](../v2/usb_monitor.py) qualifies the first K at mid-bit, recovers phase from later D− transitions, decodes NRZI and removes stuffed zeros. The other lane measures the start and duration of the both-low SE0 interval. The host checks SYNC, the PID complement, lengths, CRC5 and CRC16. Supported records are IN tokens, DATA0 up to eight bytes, and ACK. The [USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification) describes encoding and packet fields in chapters 7 and 8.

The [independent transmitter](../evals/usb_wire.py) uses a reflected checksum recurrence. The host checks the remainder of the received body including the wire checksum in the opposite bit orientation. In [the RTL sweep](../evidence/usb-monitor.json), 1,056 clean packets cross 24 timestamp wraps at nominal frequency and ±1.5%, with one-clock edge jitter and input skew. Fourteen malformed cases each precede a good ACK without reset. A five-clock idle glitch used to consume the next ACK. We now test idle pulses of 1–15 clocks, sustained idle SE0 and 48 cases with brief both-low overlaps during transitions. A stalled host causes a sticky lost-record flag, as expected.

This is a passive digital subset. It has no USB transceiver, bus drive, enumeration or compliance claim. The decoder’s 60–68 clock SE0 acceptance window is a test policy. Long resume signaling, arbitrary malformed streams, a mid-packet attach and recovery without a valid idle interval are outside its contract. Do not connect a USB cable directly to the ASIC pins.

## What the timed replay covers

Run `make timed` with the OSS CAD Suite version pinned in [CI](../.github/workflows/verification.yml). The gate netlist, delay files, IHP functional models and SRAM model are included. The [translator](../physical/annotate.py) checks the routed netlist against every delay endpoint and emits per-destination wire delays, conditional specify paths, sequential clock-to-Q delays and 96 SRAM read-bit delays. Icarus runs with `-gspecify` at 1 ps resolution. Power fillers have no logic behavior. The flop asynchronous resets are tied high.

| Corner and SDF column | Latest pin change in the 7,389-clock test | Latest in the 2,201-clock combined demo |
|---|---:|---:|
| Slow, maximum | 4,849 ps | 5,993 ps |
| Typical, typical | 3,049 ps | 3,763 ps |
| Fast, minimum | 2,063 ps | 2,541 ps |

The [first test](../evidence/timed-gls.json) includes local replies, firmware SRAM lookups at four phases, three select cancellations and six stops, resets or tile disables while a reply is pending or driven. The comparison checks 6,101 status reads and 110 output transitions per corner. Adding 30 ns to the SRAM read path in the same simulation binary first breaks a firmware reply at clock 423. The earlier local reply survives.

The [combined subset](../evidence/position-gls.json) covers 13 position replies, a DATA0 packet ending in a stuffed bit, eight host records, 1,748 post-start host samples and 82 output transitions per corner. The checker predicts transitions independently from RTL and the previously summed output paths. It allows unknown initial state through the first reset edge. The disabled data pins may settle through the second edge. The event log subsequently checks raw data and enables, including changes between sampled edges.

These are four-state, inertial propagation simulations. The functional SRAM model sees delayed ports. There are no simulator setup/hold notifiers. The [static timing reports](../physical/oe_margin/joint.md) cover those constraints separately. Stimulus changes at the falling edge. The tests exclude analog pulse response, metastability, unmodeled pad and board delay and real power cycles. See the [hosted run provenance](checkpoint10-hosted.json) and [precheck results](checkpoint10-precheck.xml) for the pinned layout.

## FPGA feasibility

For an offline fit we picked an ECP5-85F in CABGA381. The [inferred memory](../experiments/ecp5_ram.sv) maps each single-port SRAM to two 16-bit banks. The frozen top always writes whole halfwords, never reads while writing and ties off BIST. With that substitution the RTL matched the original memory model on both the 7,389-clock lookup and recovery trace and a 26,008-clock combined trace. We check driven bits and enables after the first reset edge and host data after the second.

| Device speed grade | Routed internal clock estimate | Target | Longest synchronous path |
|---|---:|---:|---|
| 6 | 40.75 MHz | Missed 48 MHz | Block RAM to output data |
| 8 | 53.24 MHz | Met 48 MHz | Block RAM to output enable |

Both runs use 11,436 combinational cells, 2,441 flip-flops and six block RAMs. [Results](ecp5-fit.json) use Yosys 0.65+11, nextpnr-ecp5 0.10-70-g2669f0d9 and seed 1. Reproduce from the repository root with the OSS CAD Suite on PATH.

```sh
python3 -m experiments.ecp5 --memory-only
python3 -m experiments.ecp5 --speed 8
python3 -m experiments.ecp5 --speed 6  # exits nonzero on the missed constraint
```

The [fit script](../experiments/ecp5.py) leaves logs and reports under `build/fpga`. The fit keeps the ASIC interface, including separate input, output and enable ports. Board pins are unconstrained. No bitstream is produced. A board test still needs a 48 MHz clock, pin constraints, bidirectional buffers and an external controller. Measure the final request edge, first driven bit and release at the connector. For the combined run, use a digital receiver for the USB signals and a host that can drain the records on time. Slowing the core without changing the monitor firmware would move its sample points.
