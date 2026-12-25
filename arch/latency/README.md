# Potato Chip V2 latency-first hybrids

**Advance the write-through table with a fused lane fallback (`mirror`) for latency.** The hardware returned a fresh first bit in three chip clocks on all five accelerated workloads once programmed. A separate mixed program sent some commands to real firmware for a live SRAM read. Those replies took up to ten clocks with four lanes active. Keep `fused` as the smaller reference and `lean` when a local table is unnecessary. S13 remains the competition entry.

## What changed

The earlier V2 hybrid sent events to an external host. Here, an eight-bit receiver feeds the S13 lane group's waiting instruction through a local RX queue. A firmware result goes through the TX queue to a registered serial shifter. The front end can handle a command immediately when firmware has prepared a suitable rule. A miss runs lane code. Each build includes one four-lane group with the actual synchronous 256 × 32 SRAM model. The bench loads its instruction and data image directly while stopped.

Claude Code dispatched separate agents for the RX bypass and the two-way bypass. Codex ran independent parallel queue and firmware test threads, developed the two controls and the rule hardware, and tested an additional agent's fused instruction implementation. Claude recommended checking whether an SRAM write could make a prepared reply stale. The resulting experiment led to the tenth design.

## Worst latency with four lanes active

Measured in chip clocks, from the last command bit at the external input through synchronization to the first valid driven reply bit. Columns are maxima across tested phases. A late computation is timed at the point when it could have driven the pin. The output stays disabled after a missed deadline. Every maximum below was also observed on a delivered response with a generous gap.

| Design | Echo | XOR | Running sum | Register | Table | Mixed slow path | Repaired logic µm² |
|---|---:|---:|---:|---:|---:|---:|---:|
| Registered RX and TX (`queued`) | 12 | 16 | 16 | 20 | 24 | — | 88,458 |
| RX bypass (`rx`) | 11 | 15 | 15 | 19 | 23 | — | 88,184 |
| TX bypass (`tx`) | 11 | 15 | 15 | 19 | 23 | — | 88,628 |
| Both bypasses (`both`) | 10 | 14 | 14 | 18 | 22 | — | 88,104 |
| Both and fused instructions (`fused`) | 6 | 6 | 6 | 10 | 10 | — | 90,679 |
| Rules with ordinary firmware (`tiny`) | 3 | 3 | 3 | 3 | 22 | 22 | 97,818 |
| Rules and snapshot (`armed`) | 3 | 3 | 3 | 3 | 3 | 22 | 112,964 |
| Rules and fused instructions (`lean`) | 3 | 3 | 3 | 3 | 10 | 10 | 100,480 |
| Snapshot and fused instructions (`combo`) | 3 | 3 | 3 | 3 | 3 | 10 | 114,865 |
| Write-through table and fused instructions (`mirror`) | 3 | 3 | 3 | 3 | 3 | 10 | 115,161 |

The five columns use different programs. The mixed program uses one image to handle low-half commands with a hardware XOR and high-half commands via a firmware SRAM lookup. A row with a dash had no classifier for this separate mixed program. Each result is a measured bound for these cases. An arbitrary firmware handler may take longer.

### What firmware can do

The [stock assembly](firmware.py) issues TAKE, computes a result, then executes PUT to a reserved port. Additional lanes continuously use a different port. In isolation, 11,760 stock replies passed. With four active lanes, a register command took 12 clocks and a table read took 16 clocks **after** the lane accepted the input. Reserving a group for one responding lane helps. With two queue bypasses the complete one-lane table read took eight clocks, versus 22 with four active lanes.

The [experimental lane](fused.py) adds four operations. RXALU receives and computes, TXALU computes and emits, RXIF receives and branches, and RXLD reads memory using a masked index. It passed the same 11,760 replies plus 1,200 stock and 720 mixed and optional-output cases. The instruction numbers are experimental. Opcode 41 overlaps the separate REACT trial, so a joint design would need a new encoding. These are S13 assembly programs. There is no C compiler in this experiment.

### Where the hardware helps

Firmware writes [two conditional byte operations](armed.sv) through PUT ports 0–5. Each can mask or XOR a byte, add the accumulator, update it, or select a table value. With four lanes the combined design took 49 clocks from start to arm a simple rule and 305 to populate all 16 entries from SRAM, excluding image load. Peers wait for initialization. There is no assumed atomic hot reload of a multiword program.

In the [memory and abort tests](coherence.py), another lane writes SRAM word 5 on clock 404. The original snapshot supplies the previous value in all 17 observations between that store and the software refresh on clock 513. [The write-through design](mirror.py) mirrors the low byte of committed stores to data words 0–15. A lookup simultaneous with a write sees the previous value and the next sample sees the new one. All 17 intermediate observations returned the new byte with no software refresh. The test also writes every mirrored entry and an unrelated address that could alias entry zero.

The repaired gates reproduced 165 complete transactions on the snapshot and 181 on the write-through version, plus 12 interrupted frames on each. The bench checks a one-sample deselection, early cancellation of each bit, and cancellation after acceptance. An accepted command commits once even when its reply is abandoned. The hardware table is local to the selected lane group. It is not a coherent cache for arbitrary memory or other groups.

## How deadlines were scored

[The serial workload](bench.py) is an SPI-like target with a custom turnaround. The clock idles low. Command and response bytes are MSB first with eight chip clocks per normal bit. A peer samples the first reply 4, 6, 8, 12, 16, 20, 24 or 32 clocks after the last command sample. The output must become valid at least one full chip clock earlier. The first response interval may be shorter or longer than a normal bit. The checker compares all driven bits, enable and release cycles, state, missed-deadline pulses, RX and TX handoffs and background progress. A late response must stay off the pin and be drained before the next frame. It counts as a missed deadline even if its computed data is correct.

The main sweep includes **20,240 RTL transactions**, 3,328,607 clocks including loading, and 1,540 shorter transactions replayed at both original and repaired gates. It covers all 1/2/4-lane phases, two directed commands per phase and gap, and every byte at the long gap with four lanes. In the directed eight-clock gap, ordinary firmware with both bypasses delivered 2 of 40 on time, fused firmware 28 of 40, and the accelerated five programs 40 of 40. The [saved comparison](evidence/comparison.json) gives the per-workload results.

### Four-clock challenge

We also tested every possible command byte in all four scheduling phases with the other three lanes active. There are 1,024 cases per program. A first bit appearing three clocks after the final input leaves exactly one clock of setup. This digital stress test accelerates the turnaround only. Normal serialized bits are still eight clocks apart.

| Program | Ordinary firmware with both bypasses | Fused firmware | Write-through hybrid |
|---|---:|---:|---:|
| Echo | 0 | 256 | 1,024 |
| XOR | 0 | 256 | 1,024 |
| Running sum | 0 | 256 | 1,024 |
| Register read or write | 0 | 0 | 1,024 |
| 16-entry lookup | 0 | 0 | 1,024 |
| **Total on time / 5,120** | **0** | **768** | **5,120** |

In a separate mixed program all 512 local operations were on time. All 512 live firmware lookups missed this particular deadline. The four-lane fallback needed up to ten clocks, so allow at least eleven including setup for the tested lookup. The next larger gap tested above this bound was twelve. Unbounded code needs its own budget or a supported way to pause the peer. Queues alone cannot shorten that dependency.

The integrated tests permit one outstanding command at a time. The local queues are also independently stressed with back-to-back pushes, simultaneous pop and push, stalls, overflow and reset. All four passed 13,940 clocks apiece. The judge rejected 24 damaged traces and 13 altered queue circuits. An earlier RX ring passed RTL but had an unknown read pointer on a mapped reset path. The corrected design derives the read position from occupancy. The integrated RTL and gate replays use that correction.

## Physical limits

The isolated group includes both input synchronizer stages, the reply shifter, status and test loading ports. Unused group outputs are optimized away. These areas exclude the one SRAM macro common to every design. They cannot be added to S13's full-chip area. Each raw map missed hold. [The common repair](repair.py) budgets delay cells at register data pins and SRAM inputs, buffers SRAM outputs, and drives identified high-load nets. A first pass restricted to failing endpoints left only 0.04 ps hold slack on some neighboring paths. We conservatively applied the same two delays at every register data input and charged the added area.

[OpenSTA](timing.tcl) used a 20.833 ns clock, 0.25 ns uncertainty, 0.15 ns slew, 4.1666 ns I/O budgets, 6 fF output loads and 0.95/1.05 derates with the actual SRAM and standard-cell libraries. All ten repaired maps pass setup, hold, slew and capacitance checks in the slow, typical and fast corners. The write-through variant has +4.503 ns worst setup and +0.100 ns hold. These are ideal-clock pre-layout estimates. The harness excludes the shipping host interface, multi-group arbitration, physical pad delays, extracted wires and clock-tree skew. A three-clock response assumes the specified sampled interface. It is not a full SPI conformance test, signoff or a guarantee for asynchronous peers.

## Reproduce

Run from the worktree root. The archived evidence uses Python 3.9+ and the standard library. The audit reconstructs the inputs and checks every output in the saved full and short recordings, repaired and original gate hashes, timing reports and the memory experiment.

```sh
python3 -B -m arch.latency.evidence
python3 -B -m unittest -v arch.latency.test_latency
```

For new simulations use the project toolchain, including Icarus Verilog 14.0 a6ba0eef5, Yosys 0.65+11 b423cc3bd and the IHP library. Run the commands in order. The raw and fixed evidence commands only restore archived timing for matching netlist and constraint hashes.

```sh
export PATH="$PWD/.tools/oss-cad-suite/bin:$PATH"
python3 -B -m arch.latency.test_bridge
python3 -B -m arch.latency.bridge_mutants
python3 -B -m unittest -v arch.latency.test_firmware arch.latency.test_fused
python3 -B -m arch.latency.build
python3 -B -m arch.latency.bench
python3 -B -m arch.latency.bench --scale tight mirror fused both
python3 -B -m arch.latency.bench --scale smoke
python3 -B -m arch.latency.bench --scale gate
python3 -B -m arch.latency.evidence raw
python3 -B -m arch.latency.repair
python3 -B -m arch.latency.evidence fixed
python3 -B -m arch.latency.bench --scale repaired
python3 -B -m arch.latency.coherence
```

For fresh timing in the IHP VM, place [timing.sh](timing.sh) and [timing.tcl](timing.tcl) alongside the ten `ENGINE/mapped.v` files from `build/latency` and then from `build/latency/fixed`. In each directory run `bash timing.sh queued rx tx both fused tiny armed lean combo mirror`. Copy stdout to `build/latency/raw.log` and `build/latency/fixed.log` respectively in place of the two archive restores. The command `python3 -B -m arch.latency.evidence save` deliberately replaces the local evidence after a full run.
