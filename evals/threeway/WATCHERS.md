# Watch for a pin condition, then redirect one lane

Astra's T-004 proposal, frozen 2026-12-15 before comparison results. I predict
a clear reaction win on I²C alone. I expect USB to benefit less, plain UART
code to be smaller and base to ship. Cost this version even if there is a
better design later.

Four slots total across the three contexts. Each observes two of the 16
synchronised inputs. A slot has one owner. The assembler allocates slots
statically. A multi-owner allocation is invalid. All slots start disabled.
The following are single 32-bit words and each takes an issue slot.

| Instruction | Effect |
|---|---|
| `WSET s,a,b,va,vb,mode,pc` | Bind to issuing context, select two 4-bit pin indices, desired levels, mode and local 8-bit handler PC. Disable and clear the slot. |
| `WARM s,n` | Set a 12-bit duration (1…4095), clear count and pending state and enable from the next clock. |
| `WOFF mask` | Disable and clear selected owned slots. |
| `WGET s,r` | Read latched 16-bit detection time into one base register. |
| `WACK mask` | Consume selected pending records and end handler service. No automatic return. Fall through or branch explicitly. |

Modes are **edge** (A changes to va while B is vb on both samples) and
**hold** (A and B match va,vb for n consecutive clocks). Use the same pin
twice for a single-level hold. Edge requires n=1. Use the preceding global
sample even on the first enabled clock. Hold increments from zero on each
match, fires on reaching n and saturates there until a mismatch resets it.
Acknowledge does not restart the counter. Re-arm explicitly to restart it.
All detectors use the shared input synchroniser, never the raw pad, sampler
port or data SRAM. They cannot sample bytes, drive pins or emit host records.

On clock t a pad change enters the synchroniser. It is visible at t+2.
Detection at t+2 latches the current free-running clock modulo 65536 and
sets pending for t+3. An n-clock hold adds n−1 clocks. The instruction
at detection can retire. At t+3, before issue, take the lowest-numbered
owned pending slot if outside a handler. Cancel that context's wait or
unissued instruction, discard its fetch, set busy and fetch the vector.
The first handler instruction issues at t+4, so an ordinary registered
pin write is visible no earlier than t+5. No rollback of completed work.
Normal base stalls and shared-port arbitration still apply.

Different owners can redirect simultaneously. For one owner all pending
bits and times survive dispatch. No nesting. WACK clears busy at retirement,
so another pending handler can be dispatched next clock. A new hit beats
a simultaneous WACK clear and replaces its time. A hit on an unconsumed
pending record otherwise preserves the first timestamp and sets sticky
overflow, a failed run. Explicit WSET/WARM/WOFF take priority over hits
on the slots they reset. Only reload clears overflow. Dispatch does not
alter registers or save a return PC.

| Stored field per slot | Bits |
|---|---:|
| Owner (3 lanes or unbound), enable | 3 |
| Pin indices, levels, mode | 11 |
| Handler PC | 8 |
| Duration and saturated count | 24 |
| Pending and timestamp | 17 |
| Total | 63 |

Charge 252 slot bits, three busy bits, one global overflow bit and 16
previous input bits (272 bits total, conservatively counting history even
if shared with base). Include input selection, four counters and comparators,
priority, PC redirection and readback logic in the area comparison. Use
the base clock counter. No mapped area or timing claim yet.

Example allocation for I²C: SDA fall and rise with SCL high, SCL held low,
SCL held high. Enable the high timeout only during a transaction. For USB
one hold can qualify SE0, leaving the CPU to check J and handle stuffing.
