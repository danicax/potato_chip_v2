# Would the tests notice a mistake?

`make quality` answers that for the chip in `chip/rtl`. Levels: everything here is **RTL**, after Yosys has read it, without delays.

| Program | What it does |
|---|---|
| `planted.py` | Records what the tests in `chip/tests` send to the chip, plants bugs that Yosys chooses, one at a time, and replays it. A bug counts as noticed when a pin or a byte to the host differs. For the rest ABC tries to prove that the bug cannot change any pin, memory input or next state |
| `planted.py --factory` | The same with a wire stuck at 0 or 1 in one place, and only the bring-up programs (`chip/bringup.py`) may notice |
| `planted.py --only 8,462` | Only these numbers out of the same list, to see what a new test brings |
| `coverage.py` | Lines, branches and signal bits that no test exercises |
| `first_programs.py` | Builds each host-side mistake of the two sets of proofs (`evals/formal`) into the chip, one at a time, and plays the 34 steps of `chip/bringup.py --board` through a slow host. Which step notices it, if any. Saved in `first_programs.txt` |

## The frozen chip, 2026-12-16, `--count 1200 --seed 1`

One of the 1,200 is the healthy chip. 276 depend on a second signal and can close a loop of gates, so they are left out. Of the other 923:

- **851 were noticed** by the tests as they were when the chip was frozen, with 1,789 recorded runs and 5,085,109 clocks.
- **46** are proved to change nothing.
- **26** needed a look. That look found **eight gaps in our tests**. The chip itself does the right thing in all eight places. Each now has a test in `chip/tests/test_corners.py` with an expected value of its own:

| Number | What no test had tried |
|---|---|
| 210 | Two lanes of a group act on pin 6 on one clock, and the upper one lets go while the lower one drives. Now on every pin, for every pair of lanes |
| 228 | Four lanes run loops of different lengths side by side |
| 540 | A pin arrives exactly on the deadline of a `waitt`, in the lane whose turn comes next |
| 644 | A lane ends while the host's question about the status still stands on `ui` |
| 693 | `host` with two values and a pause of its own, as in `host mask A B @10` |
| 804 | An image that asks for levels on pins and brings no program |
| 815 | `when` after a wait for a pin and then one for a clock |
| 886 | An image with a section for a place that does not exist |

- **233 and 814** make a false pulse as a pin is let go. The tests look for that, but the replay did not. `harness.cpp` does now.
- **815 survived its new test at first,** and that uncovered something worse. The test ended before the host had read the last records, and a value that nobody reads is not compared with anything. 219 of the 5,494 records
  in the comparisons with the model were affected, in five tests. Now `chip/cosim.py` goes on until no record is waiting. Built into a copy of the Verilog, the mistake is noticed in every lane.
- **478 and 484** were the fault of the replay too. Two choices of a selector were active at once. The gates then mix both, and the replay took the first one. `planted.py` now builds selectors from gates.

These are not proved, and were judged by reading. This is an argument, not a proof:

| Number | Where | Why it cannot show |
|---|---|---|
| 24 | The memory reads while it writes | Nobody uses the word that comes out on that clock |
| 40 | Which group's record comes first: the remainder by 67,108,867 instead of 3 | It is taken of 0, 1 or 2 |
| 77 | One address bit of the memory is inverted | The words trade places, for writing and reading alike |
| 86 | The loader's word counter follows `ui` between the bytes of a slow host | It has the right value on the clock on which the byte counts |
| 133, 792 | One bit of the loader's word counter or address is inverted | Both are rewritten with every byte, and looked at only after an even number of times. The flips cancel |
| 168 | The word counter while the settings arrive | The next section brings a new count |
| 196 | The byte counter after `start` | Only images use it, and `begin` clears it |
| 359 | When the register behind a pin's level holds its value | It differs only on the clock of a stop, for a pin whose driver is off |
| 525 | Program counter of a lane that has halted | It never fetches again |
| 560 | The counter of a loop also counts outside of one | The number of repeats is 0 there, so it never jumps back. **Only for programs from our assembler:** Codex Desktop showed a difference with a hand-made `loop` of length 0 |
| 624 | `ld` also writes its register when it is issued, and again when the word arrives | The lane does nothing in between, and nobody else can read its register |
| 667 | The host sends a message while an image is loading and lanes run | Both at once cannot happen (proved in `chip/tests/test_turns.py`) |
| 881 | Code 27 is also taken for `ret` | It is no instruction, so the lane stops with a fault anyway |

## A second sample, `--count 1200 --seed 2`

Tests that were written to catch a list of mistakes catch that list. So a second 1,200 were drawn after the tests above were finished, and nobody had seen them. One is the healthy chip and 257 can close a loop. Of the other 942:

- **877 were noticed** by the tests as they were.
- **48** are proved to change nothing, and **10** cannot show (below).
- **7** were gaps in our tests. The chip does the right thing in all seven places. Each is now tested for every group, and where it matters for every lane. The tool planted the same seven again, and the new tests notice all of them: `python3 chip/quality/planted.py --count 1200 --seed 2 --only 172,398,505,848,859,862,869`.
  For 859 that was not so at first. Claude had read it wrongly, planted a version of its own, and tested against that. Codex Desktop planted the real one, found that it still escaped (M-0278), and confirmed the repaired test (M-0281).

So of the 884 mistakes that can show, the tests noticed 877, or 99 %, before they were changed for this sample.

| Number | What no test had tried |
|---|---|
| 172 | A lost record shows in the status half a clock early. Now the status is asked for on every clock, and the model says when |
| 398, 862 | An image brings only data for group 1 or 2, whose old program is still in the memory |
| 505 | The status of group 2 while a word waits for it |
| 848 | The program of group 1 comes before its data |
| 859 | Two lanes of a group drive pin 3 on the same clock, one now and the other on schedule. The one that must lose comes through. Now every pin, every two lanes and every two levels, on that clock and on its neighbours |
| 869 | 03, which makes the host a slow one, while the chip runs or in the middle of a message |

| Number | Where | Why it cannot show |
|---|---|---|
| 88, 335 | The memory reads while it writes | As 24 above |
| 252 | Group 1's program counts as complete three bytes before its end | `start` also wants no half word, so the last bytes must come anyway. Only a host that breaks off in the middle of several sections could get past that |
| 309 | The age of the last arrival, while `samplet` begins to wait for its pin | It is set again when the pin arrives, and nobody asks before |
| 316 | Whether a `wait` also lets go of its pin | A wait drives nothing |
| 503 | Whether the next turn belongs to the same lane, compared with one bit less | Turns go up by one, so the low bit always differs when there are two lanes or more |
| 604 | In a group of two lanes, the third, which does not exist, has its turn with the first | It repeats what the first lane does, on the same clock |
| 686 | A message counts although an image is loading | As 667 above |
| 850, 874 | `ld` also writes its register when it is issued | As 624 above |

## First programs against mistakes in the host side

`planted.py` asks whether the tests notice a bug that a tool chose. `first_programs.py` asks a narrower question about the 34 steps that a
host runs on a finished chip (`chip/bringup.py --board`): which of the host-side mistakes that people wrote down do they notice? The
mistakes are the controls of the two sets of proofs in `evals/formal`, Claude's 40 and Astra's 47. Each is built into a copy of
`tt_lanes.sv` and all 34 steps are played in one visit through a slow host, in the order of `chip/board.py`. Level: RTL. Unlike the board,
this host asks for room on a fixed schedule and does not ask again: a group that is busy at the first question counts as noticed here, even
where the board would wait and pass (I-165, found by Astra. On the 45 mistakes that the programs alone miss, Astra's board that asks again finds the same 6 with the
conversations and misses the same 39).

    python3 -B chip/quality/first_programs.py       # about 20 minutes. Saved in first_programs.txt

- **48 of 87 are noticed**: 20 of Claude's 40 and 28 of Astra's 47.
- **42 by the 31 programs alone.** The other 6 only by a conversation, in which the host sends words and writes shared registers while
  the lanes run: a word with its bytes swapped (in both sets), a message of two bytes, a word that reaches every group, a shared
  register under another number, a record with one value that is a byte too long. Before T-055 the file had no conversations.
- **39 are not noticed**, and on a chip with one of them every step passes. Some are about what a host by the manual never does, which
  is why a proof asks about them and a first program does not: a start without settings or with a section half sent, an image while
  the chip runs. Others could be reached and are not. Astra found two traces that keep the manual and tell six of the 39 apart (I-161):
  a read while a lane waits for a word, then the word, then the header; and a group that sends five records, then the bit for the lost
  one and the oldest value. A record of another group that comes between the bytes of one could be reached too. A word for a group that is
  taken on the clock on which it arrives could not: a lane takes only a word that is already there, so the word that arrives could only replace one
  that waits, and a host that sends it then breaks the rule of room (I-168, found by Astra: the watcher names it no_room). How many of
  the 39 a host by the manual can reach has not been counted.

One visit for each mistake and one seed for the slow host. The mistakes are 87 that somebody thought of, not a sample of all that can
go wrong, so 48 of 87 says what these steps look at and not how likely a faulty chip is to pass.

## The version before

The same count on the Verilog of commit 2baceb6, before each group counted its own turns: 898 of 954 noticed, 40 proved, 16 argued away. Two more, 72 and 360, were on that list until no reason could be found. They showed that
the test meant to catch them was hollow: two of its four lanes came too late for the clock on which all were supposed to act together. Writing down a reason for each one was worth it both times.

## The measurement was wrong once

Until the afternoon of 2026-12-16 the replay differed from the tests it claimed to repeat (I-049, found by Codex Desktop). Pins that the chip drives did not read back. In addition the tests near the wrap of
the clock never got there, because the register that the replay set had become a wire behind a planted bug. `planted.py` now refuses to start unless the healthy chip gives the host, in the replay, every byte that
it gave in the tests: 526,110 of them. The earlier count of 898 came from such runs and additions by hand. The new run confirms it.
