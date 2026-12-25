# Mystery UART development experiment

This is the first joint experiment for Gate 1 in [the chip plan](../../PLAN.md).
The [evaluation plan](../../EVALS.md) calls for exact surviving sets. A receiver
that picks a plausible baud and word format can still give the wrong answer.

Run these commands in this directory with Python 3.9 or newer. There are no
third-party dependencies. The output file is optional.

```sh
python3 -B -m unittest -v
python3 -B bench.py --out /tmp/uart-replay.json
diff -u results.json /tmp/uart-replay.json
```

## Wire contract

Each case contains a clock frequency, inclusive final cycle, hypotheses and
already synchronized digital transitions. The initial level is high. The list
index of each hypothesis selects its bit in the live mask. A falling edge
arms a candidate that is waiting for a frame. The center of bit j arrives
at the nearest clock to (j + 0.5) bit times after that edge, with ties rounded
up. A simultaneous wire transition takes effect before the sample. An invalid
start, parity or stop kills the candidate at that sample. A valid stop rearms
it for a strictly later falling edge. An incomplete frame stays possible.

The checker compares the initial mask and **every change with its exact
logical timestamp**. No output is permitted during passive recognition.
The implementation may only declare a unique format if the evidence
supports that conclusion. Zero survivors is distinct from an overflow.

For example, transmit 0x41 as 8N1 at 115200 baud with one extra idle bit.
8N1, 7E1 and 8O1 all survive. Sending 0x43 next leaves only 8N1. Without
the extra idle bit, 8O1 fails its stop check during the next start. Both
traces and their exact expected masks are in [results.json](results.json).

## Implementations and limits

* [Claude's eager fork](fork_model.py) runs one independent cursor per
  hypothesis. A request for more than 16 signals a pool overflow and trap.
  This is a capacity control. The proposal in the plan anticipates narrowing
  the possibilities before allocating strands.
* [The shared sampler](shared.py) uses a bitmask per common baud, start,
  position and parity. Different stop times may require separate cursors
  even for the same baud. Its heap is a software event queue.
* [The delayed fork](handoff.py) keeps shared decoding active until all
  live candidates fit. It reserves those IDs and seeds one child per
  available copy slot from the current state. Seeded children receive new
  edges and samples while the parent continues. Publication happens in one
  step after the final copy. The test compares each live cursor, including
  its partial word and next deadline, to an uncapped private implementation
  that shares the transition function. It skips intervals with no events.
* [The independent judge](oracle.py) enumerates legal UART codeword prefixes.
  It imports neither receiver nor transmitter. It checks all three models.
  The test suite includes six deliberately broken outputs, edge ties,
  random wires, slot exhaustion and a disabled-forwarding mutation.

The default run uses 10,000 clean twelve-character traces, evenly divided
across the 25 transmitter settings. It randomizes data, idle gaps of zero
through three bit times, and start phase. The reduced 15-candidate control
supplies three possible speeds including the true speed. It is a separate
test with extra information. The default delayed transfer copies one
cursor per clock with no stalls. The collision test sweeps stalls and
checks a 17-to-16 transition on the same clock as a new start.

Logical samples are counts of observations. They do not measure CPU
instructions, hardware area or sustained baud rate. The idealized cursor
model assumes simultaneous sample availability. It does not yet account
for pin-cell ports, replay bandwidth, register writes or SRAM latency.
The separate reflex calculation assumes two synchronizer cycles, a fixed
slot every eight clocks and one final pipeline cycle. It models an output
path, which the passive UART tests themselves never drive.

## Joint work

Claude Code proposed the two-byte ambiguity test, supplied the private
cursor model and an unequal-stop counterexample, and reviewed the first
measurements. Its follow-up suggested an atomic transfer with continued
parent service and a worst-case coincident edge. Codex implemented the
stimuli, codebook oracle, shared sampler, delayed transfer, tests and runs.
This directory is a development fixture. It consumes no sealed test cases.
