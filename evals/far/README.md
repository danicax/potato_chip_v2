# Signals that arrive late

All other tests connect the chip to its partner with wires that take no time. Real signals pass pads, Tiny Tapeout's multiplexer and cables.
[Tiny Tapeout measured](https://tinytapeout.com/specs/gpio) up to 20 ns for the way in and out again, about one clock of our 48 MHz.

`way.py` puts that way between the model and the wire, in whole clocks, separately for each direction. The partner and the judge sit at the wire. "Uneven" means that every change comes in on
its clock or on the next, by chance and for each pin on its own. That is what happens when the partner does not share the chip's clock.
"Skew" makes the way out of one pin longer than that of the others, each pin in turn.

    python3 evals/far/far.py          protocols that people use: how late is too late? (minutes)
    python3 evals/far/jobs.py         UART, I2C and USB of evals/threeway
    python3 evals/far/unknown.py      the 30 practice protocols of the generator
    python3 -m unittest evals.tests.test_far      a sample of each, and programs without reserve that must fail. Part of `make check`

## What came out, on the model (2026-12-17)

The protocols that people use run at 48 MHz, the three jobs and the practice protocols in their 60 MHz harnesses. Delays are whole clocks of each.

| | One clock in all | One clock each way, uneven |
|---|---|---|
| 11 fast protocols that people use, 7 judged by Codex Desktop's judges, 4 and I2S by sigrok and our limits | all | all |
| USB at 40 and at 14 clocks per bit, all 55 conversations | all, also two clocks | all, also two clocks and 20 draws |
| UART at 521 and at 56 clocks per bit, all 38 conversations | all, also two clocks | **571 of 760 over 20 draws at 56.** The right answer changes, not the chip: see below |
| I2C at 150 clocks per bit, 94 conversations with every kind of interruption at every place in the byte (`sample.py`) | all, also two clocks | 93, `long-low` as below |
| I2C at 150 clocks per bit, all 465 conversations ([I2C_MARGINS](../../review/assurance/I2C_MARGINS.md)) | all | 464, see below |
| I2C at 22 clocks per bit | **none** | none |
| 30 practice protocols | 27. The other three also fail without delay | 23. The four more must answer within 12 to 18 clocks |

With fixed delays and no uneven edges, I2C over all 465 conversations first passes at 28 clocks per bit with one clock each way, and at 34 with two. With uneven edges, 28 and one clock passes 452 of 465, and 34 and two clocks does not pass all either. At 150 clocks per bit the one uneven failure is `long-low`: SCL is low for 2,047 clocks on the wire, but 2,048 inside the chip, which is the watchdog's limit.

Two programs had to change:

- **Our program for the practice protocols answered at the last moment allowed.** One clock of delay broke all 30. It now answers an eighth of the allowed time earlier.
- **The I2S program watched its own clock on the wire** to time its data, so the way out and in again came on top. With one clock of delay data and clock were too close. One lane now
  tells the other the time through a shared register, and the delay no longer matters.

**One wire later than the others** was missing at first. Codex Desktop showed an I2S program without any reserve that passed everything else, since the delays held up data and clock alike (M-0358). With skew it fails.
Our programs pass with one clock of it on any wire, except USB: there our own check wants both wires to change on one clock. The standard allows 210 ns between them at low speed, and sigrok still reads every message.

**The practice protocols do not survive one late wire. In the three jobs the chip drives only SDA**, so there it is the delay out of the table above (caveat 36, `python3 -B evals/far/skew.py`). With one or two ticks on any pin, a protocol that uses that pin fails our judge, which wants all wires of a side to change on the same sample. Codex Desktop checked what the peer gets: in 472 of 1,004 trials it lost the exchange too, in all two-rail protocols, because one sample with both rails high ends a frame, and in four that count the ready pulse to the sample. In the rest every word arrived. SDA one or two ticks late passes at 150 clocks per bit and fails at 22. UART and USB only listen here. A first run gave the jobs the names p0 to p6, which they do not have, and so delayed nothing; Codex Desktop found it (I-064). On S13b one pin's release and another's enable differ by at most 1.26 ns at the core, with run high. Pads and board are not measured.

The slow protocols (LIN, Modbus, Wiegand, RC5, SIRC, EM4100, CEC) passed with 3 clocks in one direction.

**Every ninth conversation was not enough for I2C** (I-065). Codex Desktop found that this sample takes 49 repeated starts and none of the interrupted STOPs or stuck clocks. Over all 465 the limits are 28 and 34 clocks per bit, not 24 and 28 as this page said before: the release after a stuck clock takes two clocks longer than the judge allows. It also showed, separately from `long-low`, a conflict that no receiver can solve: near the watchdog's deadline, two conversations that must give STOP and TIMEOUT look the same to the chip once one edge arrives a tick late. Our judge expects one exact answer there; a real partner can only expect one of the two within a stated interval.

**Which conversations the sweeps take was wrong twice** (I-065). Every ninth, the old rule, hit two of the six kinds of interruption, because they repeat with a period of six. My first repair took every ninth of each kind, 60 with all kinds, and was wrong too: a byte with its ACK has nine clocks, so every stuck clock it took came at the same place in the byte, where the chip has already let go of SDA. Not one of the 60 asked the chip to release SDA when the watchdog ends a stuck clock, which is what I-065 is about, and all 60 passed at 24 clocks per bit with one clock each way, where the chip is too late. Codex Desktop found that and proposed the rule now in `sample.py` (M-0505, [SAMPLE_REVIEW](../../review/assurance/SAMPLE_REVIEW.md)): every eighth of each kind of interruption, both conversations that hold SCL up to the watchdog's limit, the four random ones and every conversation with such a release. That is 94 of 465. Of these, 14 fail at 24 clocks per bit with one clock each way and at 28 with two, each for the late release, and all 94 pass at 28 with one and at 34 with two, as over all 465. `evals/tests/test_far.py` checks the first pair. `jobs.py --only i2c` passes all 94 at 150 clocks per bit with up to two clocks each way, and 93 with uneven edges, the one being `long-low`. At 22 clocks per bit it passes all 94 without delay, 20 with uneven edges and none with one clock. `skew.py jobs` gives what it gave before: SDA one or two ticks late passes all 94 at 150 and none at 22. The comparison of the three jobs with the Verilog (`chip/tests/test_cosim.py`) takes the same 94 and passes. The spike counts of `spikes.py` still use the old sample, as their saved output says. A speed limit still needs all 465.

**Every ninth was not enough for UART and USB either** (2026-12-19). It took 5 of the 38 UART conversations and 7 of the 55 USB ones, and none of those made for a limit: for UART the tie, the start bit one clock wide and 22 of the 25 combinations of rate and format, for USB bit stuffing, packets back to back, the short end of packet, the jitter at its limit, 31 of the 34 places to cut a packet off and both conversations that must report an error. This page said "all" for both from those 12. Now all are taken, here and on the Verilog (`sample.py`).

USB holds: 55 of 55 with every fixed delay up to two clocks each way and with uneven edges, at 40 and at 14 clocks per bit, and none of 1,100 trials fails in each of six settings with 20 draws.

UART passes all 38 with every fixed delay up to two clocks each way. With uneven edges it misses the judge's answer in 152, 189 and 140 of 760 trials at 56 clocks per bit, for none, one and two clocks each way, and in 29, 51 and 36 of 228 at 521 (`draws.py`, saved in `draws.txt`). **In all 2,964 trials the judge's own decoder, listening behind the same delays, tells the host exactly what the chip tells it** (`Reference` in `evals/threeway/uart.py`, which shares no code with our program). A UART program for 59 clocks per bit in place of 56 agrees with it in 8 of 38, so the comparison can tell them apart.

The reason is the job, not the delay. The chip must say which of 25 guesses, five rates in five formats, still fit what it heard. A guess at half the sender's rate takes its sample on the very clock on which the data changes. At 56 clocks per bit some guess does that in 22 of the 38 conversations, and 20 of those are the ones whose answer changes; the other two never changed in 60 trials each, nor did the 15 that have no such guess. The last, `none`, has a start bit one clock wide, which is gone when its falling edge comes a clock late and its rising edge does not (28 of 60 trials). Of 4,025 guesses that changed, 3,100 sample on the clock of an edge and the other 925 are `none` (`uart_edges.py`, saved in `uart_edges.txt`). So this is the watchdog's limit again: the test has an exact answer only while every edge takes equally long, and a partner with a clock of its own cannot expect one. What it does not show is a receiver that could do better. And the chip never gave up the right answer: in the 25 conversations that send one byte at one rate in one format, it ruled out the format that was really sent in none of 1,950 trials.

Not tested: delays of less than a clock, and whether the competition's own UART traces put samples on edges.

**One draw of uneven edges is not the rate.** Uneven delay picks each edge's clock from one fixed seed, so `464 of 465` above is a single draw. `long-high` and `long-low` hold SCL for exactly 2,047 clocks, the watchdog's limit, and one clock more inside the chip turns the answer into a timeout. Over 40 other draws (`draws.py`, saved in `draws.txt`), at 150 and at 120 clocks per bit, `long-high` fails 12 and `long-low` 6 with one clock each way, and 13 and 12 with two. The 94 conversations of the sample, 5 draws each, fail only at these two: 4 of 470 with one clock, 5 with two. This is the conflict described above: a partner at the limit can only expect one of the two answers. A spike also moves every later draw of this model, which can tip these two without being the cause.

Two corrections to the first version of that count. It changed Python's random generator for everything, so what the partner sent changed with the draw as well. Codex Desktop found it (M-0511) and counted again with fixed traffic, with the same totals ([frozen_draws](../../review/assurance/frozen_draws.py)); now only the way to the chip is drawn again (`Way.redraw`). And not every failure is the watchdog. With two clocks, 3 of the 13 and 1 of the 12 are a START that the chip reports at clock 9, before the partner has sent anything. The model lets the pins show any level until the first real level arrives, and when that looks like SDA falling under a high SCL, the program in use reports it: on 32 of the 64 possible first three clocks, also on the Verilog (Codex Desktop, M-0513, [startup_draws](../../review/assurance/startup_draws.py)). With the bus idle from the start, as in every other test, it reports nothing. Which levels the pads show when a program starts was not measured.

## What this does not show

Delays here are whole clocks, and only one wire at a time is later than the others. Slow edges, reflections, levels and the difference between rising and falling edges are not in it.
Programs that others write have the same two traps. [The manual](../../chip/MANUAL.md) names them.
