# How Potato Chip V2 compares with public designs

26 December 2026 · Checkpoint 10 · [Jane Street's judging criteria](https://blog.janestreet.com/protocol-emulator-asic-competition/)

**The best reason to look at V2 is the work it finishes by the third clock.** The last request bit can change the very first bit driven, even when the answer depends on accumulated state. A separate test shows ordinary firmware continuing to observe an unrelated bus during replies. The largest gap is evidence that a new user can implement a surprising protocol and connect it to an actual device.

These are ten public projects selected for relevant comparisons. The links pin the revisions inspected. Their results come from the authors' reports and test sources. We did not rerun their designs, confirm entry status or see private submissions. There is no common benchmark or official ranking. The competition puts flexibility first and specifies no fixed weights.

## What does “three clocks” buy?

| Design | Published operation | What changes the interpretation |
|---|---|---|
| [Potato Chip V2](last-bit.json) | Three clocks at 48 MHz from final request sample to first driven reply bit. A fourth clock allows setup. | A local rule can update an accumulator. The [mixed lookup](verification.md) takes 7–10 clocks in firmware. One reaction transaction can be active. |
| [MatchWire](https://github.com/UlrikTJ/matchwire-asic/blob/66a09ffe159d5b050482f12cdc2e8c5891b7c7aa/README.md) | Three clocks at 50 MHz from a pin change to a rule response, excluding pads. | Four parallel rule banks can be combined. Its published SPI target uses queued data. The quoted time does not measure the state update below. |
| [Cleo](https://github.com/NotCleo/JS-PE/blob/afcf8355f5e570228217efe154d3426c0c78b591/docs/timing.md) | An armed instruction reacts in 3–4 clocks plus pads. Its 1 MHz SPI target takes 3 clocks from select to drive and 4–7 from clock to MISO. | The start event and instruction readiness matter. Its four engines have compiler-checked arming deadlines. |
| [TRIPWIRE](https://github.com/Kanishk234/protocol-emulator-asic/blob/fbf229cb3fc2f51e157d7e94cc9827218be8f882/README.md) | Seven clocks for its isolated pin rule, with a loaded priority case also tested. | The closest hybrid. Two lanes watch 12 rules each while SRAM programs run. Its [FPGA evidence](https://github.com/Kanishk234/protocol-emulator-asic/blob/fbf229cb3fc2f51e157d7e94cc9827218be8f882/fpga/pynq-z2/RESULTS.md) includes a codec and laptop. |

These figures use different operations and points of observation. They support no claim that V2 is fastest. The [matched V1 comparison](../evidence/baseline.json) uses the same edge, capture rule and pin judge. Its worst XOR/strobe first drives were six clocks for V1 firmware, four with early decision and three for V2.

### A test another design can run

The original [signed-position demo](demonstration.md) receives the sign last and sends the low bit first. The final sign cannot affect that bit. Reverse both bit orders and try this.

1. Begin from reset. Send signed seven-bit increments of +63, +63 and +1, bringing the byte to 0x7F.
2. Compare two otherwise identical traces. Request 0000000 in one and 0000001 in the other. Only their final data bit differs.
3. The first answer is 0x7F, the second 0x80. The first output bit **must change** from zero to one. Test the complementary wrap from 0xFF to 0x00 as well.
4. Use idle-high clock, active-high select, falling-edge capture, most significant bit first. Normal bit cells last eight chip clocks. Start the reply four clocks after the last request edge. Require stable data one clock early, check the entire byte and grade the driver enable every clock.

[The paired test](../v2/last_bit.py) covers all 64 six-bit prefixes, two carry boundaries and four scheduling phases. With one data setup clock and one hold clock, all **512 pairs** produced opposite first bits at clock three. The stimulus includes 1,024 scored replies plus a zero-delta readback after every scored reply and additional setup frames. The measured latency starts at the request edge. The data changes one clock earlier. The paired test uses the foreground image alone. The [concurrent run](demonstration.md) uses the original bit order. Neither test establishes pad timing, rules out internal speculation, or shows that a competitor would fail.

Run `python3 -m v2.last_bit --check` for RTL. Run `make timed` to also exercise two pairs (one positive range and one negative range) at three routed timing corners.

## Which evidence would change the comparison?

| Public design | Evidence worth matching |
|---|---|
| [Tessera](https://github.com/Het-Bhavsar/tessera/blob/5663eba4023c6fd2fb923684b845d41b16a65d7f/blind/README.md) | A public draw selected eight of 29 unseen tasks. Independent sigrok decoders accepted all eight RTL traces. Its [Pico 2 I²C tests](https://github.com/Het-Bhavsar/tessera/blob/5663eba4023c6fd2fb923684b845d41b16a65d7f/fpga/vaaman/parts/reports/2026-12-22-60mhz-i2c/i2c_report.md) and [netlist equivalence](https://github.com/Het-Bhavsar/tessera/blob/5663eba4023c6fd2fb923684b845d41b16a65d7f/formal/netlist/README.md) are separate evidence. |
| [Escapement](https://github.com/parthDOOM/escapement/blob/e16189eda4dc987ab72d5406f293320d560e6330/docs/04-VERIFICATION.md) | Reports certificates for 107 programs and formal checks of 55 instructions. The [FPGA log](https://github.com/parthDOOM/escapement/blob/e16189eda4dc987ab72d5406f293320d560e6330/fpga/results/2026-12-23-bench/RUNLOG.md) records USB keyboard use, Ethernet and live replacement without disturbing I²C. Its timing assurance stops at digital registers. |
| [Chronium](https://github.com/jeddfadhley/protocol-emulator-asic/blob/f87a6900465163e9c94919cbe95dd00bb14a5a10/stranger/ROUND5-RESULTS.md) | Agents produced 65 of 68 transmitter solutions without host help. Its [hardware matrix](https://github.com/jeddfadhley/protocol-emulator-asic/blob/f87a6900465163e9c94919cbe95dd00bb14a5a10/docs/lab-2026-12-14.md) preserves harness faults, failed cases and reruns, including a counted PS/2 failure. |
| [Nuntius](https://github.com/AKLN0401/Nuntius/blob/64aae83960d40fa0df03e8ba7243b4bd1499644b/docs/flexibility_trial_results.md) | Three post-freeze draws covered Qi, HDMI-CEC and SD. It states exactly what was exercised. SD used command arguments and a modeled card, without a block transfer on data pins. |
| [Splice](https://github.com/dhruvauppaluri/Dhruva-Uppaluri-JaneStreetASIC/blob/059de202e547635ef40ab2f786a525782e576022/docs/blind/RESULTS.md) | Runs state graphs directly from SRAM. Reports 18 drawn tasks checked against a model, sigrok and RTL. Agent access restrictions were on trust. |
| [PivotVLSI](https://github.com/pivotvlsi/jane_street_asic_protocol_emulator/blob/cb7f563583d18ac8efc01b95ef186848fea4c046/README.md) | [A ten-core simulation](https://github.com/pivotvlsi/jane_street_asic_protocol_emulator/blob/cb7f563583d18ac8efc01b95ef186848fea4c046/verif/tb_10core_simultaneous.v) includes mid-run debug. V2's twelve contexts share three schedulers. They do not constitute twelve independent cores. |
| [Janus](https://github.com/duydat291007/Janus/blob/e8fa54e7d8529dda0300aae02cfee58b6c327b23/README.md) | The same program describes a conversation from the controller, target and passive observer roles. A useful test of abstraction and reuse independent of throughput. |

## Judgment

Claude independently identified Tessera and Escapement as the toughest comparisons, TRIPWIRE as the nearest architecture and MatchWire as the main challenge to a speed headline. We agree that V2's routed propagation checks are strong. Several peers go further on end-to-end proofs and external hardware. The 209 V1 compatibility passes and our constrained post-freeze exercise cannot substitute for independent authorship.

Keep functional RTL frozen. Publish the task pool and failure rules before a public draw. Give a new author the programmer's guide and tools. Require one real receive or reply role, an independent observer, all failure traces and the image size. For a speed comparison give competing implementations the exact paired workload above and publish the maximum first-drive time and any lost frames. A measured tie would still be useful.
