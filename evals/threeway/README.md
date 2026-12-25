# T-008 pin and host tests

These are **model** tests for [T-004](../../tasks/T-004.md). The Python
receivers are calibration devices. They have no instruction, memory, port
or synchroniser delays imposed on them. Their reaction times have no place
in the architecture rankings. The watcher proposal is in [WATCHERS.md](WATCHERS.md).

Run from the repository root with Python 3.9 or later.

```sh
python3 -m unittest discover -s evals/threeway/tests
```

The controls mutate accepted pin recordings and host logs. Each must fail
its named rule, including a missed timeout during ACK, a first-match mask
and a single SE0 sample reported as EOP. The reference sweep uses seed 83,
three extra cases per job, both nominal and eight clocks per bit. That is
1,110 captures. To connect a device, replace `reference(job, b)` below
and pass the same firmware for every case of a job at a given speed.

```python
from evals.threeway import NOMINAL, capture, cases, judge, reference

for job, b in NOMINAL.items():
    device = reference(job, b)
    worst = 0
    for case in cases(job, b, seed=83, count=3):
        trace = capture(case, device, program=b"")
        worst = max(worst, judge(case, trace, device.host))
    print(job, worst)
```

## Common contract

- `cases(job, clocks_per_bit, seed, count)` yields the entire directed
  suite plus `count` extra random cases. The seed also varies data and
  launch phase in directed cases. Use identical seeds for all designs,
  then rerun on fresh seeds. No case identifier, expected result, planned
  interruption, actual sender speed or capture length goes to the device.
- `capture` uses [Backend](../pins.py), `case.wires`, `{"peer": case.peer()}`
  and `case.limit` with `clock_hz=60_000_000`. The judge rejects traces
  labelled at the legacy 30 MHz. The first sample is clock zero, immediately
  after `load`. Leave at least 256 quiet clocks for firmware setup at all
  speeds. Reset `host` on load. Append `(clock, kind, value)` at the actual
  output clock, with integer zero for markers. A result of sampling t can
  be visible from t+1. Include synchronisation and queue delay exactly once.
- `judge(case, trace, host)` returns the largest response delay in clocks
  across all required pin changes and host events. It checks the peer
  stimulus against the script and the resolved levels against both drivers.
  A missing, extra, reordered, premature, late or wrong record fails. Catch
  `evals.judges.Violation` and retain its `.rule` and the case name. A failed
  case disqualifies that run. Let harness errors propagate.
- One B is the requested integer clocks per bit, at least four to resolve
  sub-bit phases. Nominal B is 150 for I²C, 521 for UART and 40 for USB.
  Other values scale a digital stress test. Compare latency at common B.
  Test the full suite at each candidate speed, since rounding can produce
  non-monotone results. Host deadlines, warm-up, timeouts, the fixed reply
  and malformed-packet reporting below are benchmark choices.

## I²C target · 461 directed cases

`scl` and `sda` are open drain with ideal pull-ups. The target never
stretches SCL. It accepts 7-bit address 0x52, acknowledges writes of zero
through four bytes and returns 0xA5 on each read until the controller NACKs.
Flip each address bit separately in both directions of transfer to test
silence. After every interruption send a fresh addressed transfer.

| Host record | Deciding sample | Deadline |
|---|---|---|
| `start` | SDA falls while SCL stays high, including repeated START | B |
| `stop` | SDA rises while SCL stays high in a transaction | B |
| `byte` | Rising SCL of the addressed write data ACK, including just before a high-phase timeout | B |
| `timeout` | 2,048 clocks from START or the last SCL edge while active | B |

The address and read bytes do not go to the host. The timeout is a scaled
34.13 µs watchdog on either SCL level. It ends the transaction. A resulting
SDA release while SCL is high cannot also earn a STOP. Two 2,047-clock
holds verify that a slow controller can still finish. B is limited to 1,024
here to keep ordinary holds short compared with the watchdog.

[NXP UM10204 rev. 7](https://www.nxp.com/docs/en/user-guide/UM10204.pdf)
§§3.1.3–6 and 3.1.10 define data stability, delimiters, ninth clocks and
addressing. At 400 kHz use 80 clocks low and 70 high. Table 11 allows
0.9 µs for Fast-mode data and ACK validity, 54 clocks. Require each change
of SDA drive within max(1, floor(54 B / 150)) clocks from the SCL fall,
or from expiry for timeout release. Score the actual enable even if the
controller also sinks SDA. No extra drive changes are allowed.

For each of the 45 write and 27 read slots, request STOP, repeated START
or a stuck clock in each phase. A low-phase delimiter request prepares
SDA under low SCL. Only a high-phase SDA edge can delimit. If the target
is sinking an ACK or a zero, attempt the change, then retry at the first
released slot. A hidden change has no effect on the receiver. The foreign
address and master ACK slots exercise visible delimiters within a ninth
clock. The stuck cases really do stop inside the named phase, even while
the target holds SDA low.

## Unknown UART · 34 directed cases

`rx` and `end` are input only. The first high `end` marks the **inclusive**
last sample. It stays high during the reporting window. Emit exactly one
`mask` within 2B clocks of that sample. Its bit order is slowest baud first,
then 8N1, 7E1, 7O1, 8E1, 8O1 within each baud. Zero is a valid answer.

Use [the original wire rules](../mystery_uart/README.md#wire-contract)
and [codebook oracle](../mystery_uart/oracle.py). Nominal B selects exactly
9,600, 19,200, 38,400, 57,600 and 115,200 baud at 60 MHz. For the sweep use
60 MHz divided by 12B, 6B, 3B, 2B and B, rounded to whole baud. A common
synchroniser delay shifts rx and end together. Preserve the fractional
centre schedule, sample transitions before checking a bit, rearm strictly
after a valid stop and keep incomplete prefixes alive. Only the final set
is scored here. All 25 transmit settings, a unique result, ambiguity, a
zero set, edge ties, idle, gaps and truncation are included.

## USB low-speed receive · 51 directed cases

`dp` and `dm` are input only. The following references are to the
[USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification)
([base document, chapter 7](https://www.seriesten.org/docs/protocols/USB_2.0_Specification.pdf#page=179)).
This is the upstream **line decoder**. It delivers complete bytes after
SYNC, including any PID. Drop a partial byte at EOP. On the seventh one,
emit one `error`, suppress further data until EOP and let the host discard
that packet's earlier bytes. Report `eop` even after a stuffing error or a
cut inside SYNC. Then accept the immediately following packet.

| Wire feature | Limit and source |
|---|---|
| States and framing | Low-speed J = 01, K = 10, SE0 = 00 in D+, D− order. SYNC KJKJKJKK, NRZI zero toggles, one holds. §§7.1.7.1, 7.1.7.4.1, 7.1.8, 7.1.10 |
| Bit order and stuffing | LSB first (§8.1). Insert zero after six ones, counting the last SYNC one and stuffing even just before EOP. Seven ones is an error (§§7.1.9–7.1.9.1). |
| Rate | 1.5 Mb/s ±1.5% (§7.1.11 and Table 7-10). Vary frequency, so the ideal period is B / (1 + fractional error). |
| Upstream source jitter | TUDJ1 ±95 ns to the next edge, TUDJ2 ±150 ns across two transitions, **including** frequency tolerance. Tables 7-5 and 7-10, Fig. 7-49. Limit total interval errors to ±5 and ±9 whole clocks at B=40. |
| Last edge to SE0 | TLDEOP −40 to +100 ns relative to an integer number of nominal bits. Table 7-10 and Fig. 7-50. Whole-clock range −2 to +6. |
| Crossover | TLST allows up to 210 ns of SE0 during a differential change (§7.1.4, Table 7-10). Exercise one and twelve clocks at nominal speed. |
| EOP | Two bits SE0 then J (§7.1.7.4.1). Source TLEOPT 1.25–1.50 µs (75–90 clocks). Separately test the receiver minimum TLEOPR 670 ns (41 clocks). §7.1.13.2 and Table 7-10. |
| Spacing | Two bit times minimum from SE0→J to next J→K, including EOP's J bit (§7.1.18.1). |

Scale time limits in proportion to B and round bounds inward to whole
clocks. The jitter test measures actual transition intervals. Truncate at
every physical bit boundary of a stuffed stream, including just after a
stuffed bit, and follow each cut with an ACK packet. The byte and error
clocks start at the final deciding symbol's leading boundary. For a one
without a transition, extrapolate from the last crossing at the sender
rate. EOP starts its response clock on return to J. All three records have
a 2B deadline.

## What a pass leaves open

Static traffic and finite captures can reward memorising traces, reporting
a correct final UART mask after wrong intermediate guesses, or handling
only short packets. A USB decoder can pass without PID checks, CRC, hub
dribble, reset, enumeration or any transmitter. These tests do not cover
analog thresholds, metastability, board delays, real host backpressure,
program size, timing closure, area or performance of any architecture.
Inspect the firmware and resource accounting separately.
