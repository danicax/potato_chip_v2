# Image and board timing certificates

The optional G3 compiler checks the **emitted image** against a board contract before writing the binary. It can recheck an image without source code or the compiler's Python metadata. This is static worst-case analysis of a restricted instruction set. It assumes correct operation of the registered checkpoint 10 hardware and does not prove electrical behavior.

```sh
mkdir -p build/cert
python3 -m v2.certify examples/handler.asm --period 10 --board examples/board.json \
    --output build/cert/handler.bin >build/cert/handler.json
python3 -m v2.certify build/cert/handler.bin --period 10 --board examples/board.json \
    --verify build/cert/handler.json
```

Run `make certificates` to reproduce and verify the checked-in [handler](../evidence/certificates/handler.json) and [XOR](../evidence/certificates/xor.json) certificates. A stale binary, board contract or layout snapshot fails verification.

## From machine words to clocks

The [analyzer](../v2/certify.py) accepts the compiler's single group-zero profile layout with an optional packed table. It checks the preamble, lane count, data bounds, actual dispatch target, background loop and final jump back to receive. It rejects extra sections, unknown or blocking instructions, backward branches before a reply and unintended fallthrough. Additional programs, including the combined USB demonstration, need a separate interference argument.

Every path must start with one receive, produce one reply and rearm. The checker traverses both outcomes of each encoded branch, including paths that data might make infeasible. Each additional instruction costs one turn. SRAM costs at least two clocks or one turn, whichever is longer. A firmware request can wait another zero through three clocks for its first issue. A local rule avoids this wait. The profile watchdog and mailbox budget are checked separately.

For the [example handler](../examples/handler.asm) with four lanes, the slower of two paths visits PCs 1, 5, 6 and 7. Three clocks of input and output logic, three clocks of alignment and three extra turns give an 18-clock upper bound. A branch that invokes firmware on an image with zero mailbox budget is rejected even if the caller still labels it a three-clock local rule.

### Cross-check at the digital pins

The [RTL regression](../tests/test_certify.py) sends all 256 byte values at every scheduler phase with one, two and four lanes, with filtering off and on. The worst observed first drive equaled the predicted bound in all 18 combinations across **10,752 frames**. Entries below are chip clocks for 1 / 2 / 4 lanes.

| Program | Direct | Filtered |
|---|---|---|
| Local XOR | 3 / 3 / 3 | 5 / 5 / 5 |
| Local XOR or firmware table lookup | 5 / 6 / 10 | 7 / 8 / 12 |
| Two-path firmware handler | 6 / 10 / 18 | 8 / 12 / 20 |

This sweep checks the digital schedule with ideal sampled inputs. Direct cases use 10 clocks per bit. Filtered cases use 16 and a 135 ns release limit to allow for the two extra clocks. The external timing budget below is calculated separately.

## From clocks to external pins

The [example board](../examples/board.json) is an **assumption**, with delays in integer picoseconds. Each pair is [minimum, maximum]. The five paths cover incoming serial clock, command data and select, plus outgoing data and driver enable. Supply your own pad, mux, cable and receiver bounds. Include clock and data skew in those intervals. The checker adds checkpoint 10's separate routed data and enable arrivals for the actual output pin, taking the extrema over both polarities and all nine SDF selections. It uses exact 48 MHz arithmetic and rounds margins down. Jitter is the maximum deviation per external event. Two independent events can move in opposite directions. Aperture bounds how early or late each input can be recognized at a sampling edge. The checker charges it twice between two inputs and once from an input to a peer deadline. For open drain give a positive maximum rise time from release to a valid high. The release limit measures time to high impedance from external deselection.

The contract describes one completed request at a time. Boot with select inactive. Hold the bus idle for at least the reported idle clocks after START and between frames. Start select and each command bit half a period before sampling. Hold the final command bit through the response. The first capture gap is the encoded budget plus the base response and one clock for setup. Return the clock to idle after the smaller of half a normal period and half that gap rounded down. Use symmetric cells thereafter. Deselect and return the clock to idle together half a period after the last capture. The filtered receiver budgets for the later of those two arrivals. Keep the other inputs stable through release.

The analysis allows up to one clock of input sampling phase. A response observed at sample three was launched at edge two, so a full clock of phase and two registered stages consume three periods before output propagation. The checker bounds the shortest sampled pulse, data setup and hold, select skew, first and following reply setup, peer hold, maximum selected idle time and release. Negative margins fail compilation. At the example settings local XOR has 2,484 ps first-bit slack. Adding 2,485 ps of peer setup fails.

### Two regressions worth keeping

A review with Claude caught an omitted input aperture on the outbound deadlines. With a 4 ns aperture the original checker accepted XOR. A clock transition just before sampling could consume more than the 2.984 ns then reported. The corrected checker rejects that case. The phase sweep includes a sample just one third of a picosecond before the eligibility boundary.

A separate RTL replay moved the final clock return from three clocks before deselect to three after it. With the filter enabled, returning one clock late delayed release from five clocks to six. Returning two clocks late allowed release at five again. The extra clock matters because the filter compares the whole input tuple. An intervening change can restart qualification. The release budget now covers the slower incoming path.

These are conditional bounds. They exclude synchronizer failure, clock drift beyond the stated jitter envelope, unexpected bus ownership, reset or abort during a frame, analog ringing, and protocol semantics. The certificate records the board inputs, image digest and layout report digest. It is reproducible evidence, not a signed attestation. Recheck the exact bytes at load time. See the [adversarial tests](../tests/test_certify.py).
