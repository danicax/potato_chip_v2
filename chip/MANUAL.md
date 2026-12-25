# Programming the chip

Twelve small processors, called lanes, that drive and watch seven pins on exact clocks. This page is all you need to write a program. Numbers are in chip clocks. At 48 MHz, the speed we plan for, one clock is 20.8 ns.
They were measured on the chip's Verilog.

## The machine

- **Pins.** Seven, named by you. Each drives 0, drives 1, or is let go (`Z`). Every lane can read and drive every pin.
- **Groups and lanes.** Three groups. A group runs one program, on 1, 2 or 4 lanes at once. With 1 lane it issues an instruction on every clock, with 2 lanes each lane issues on every second
  clock, with 4 on every fourth. A lane's turns are its own: nothing that other lanes do can delay it.
- **Registers.** Each lane has `A`, `B` and `S`, 16 bits, and the last bit it sampled. At the start `B` holds the lane's number in its group (0 to 3) and the others 0. Arithmetic wraps at 16 bits.
- **Memory.** A group holds up to 255 instructions and up to 256 data words of 16 bits. They share one memory, the program from one end and the data from the other. Beside N instructions there is room for
  2 × (255 − N) data words, and never more than 256: all 256 up to N = 127, 110 at N = 200. Data can be loaded with the program. Only lanes of the same group see it.
- **Shared registers.** Eight, 16 bits, 0 at the start, for passing values between any lanes. A lane may also keep its own values there when its three registers are full: `put` and `get` take one turn.
- **The clock.** A 16-bit counter that starts at 0. A program's first instruction issues on clock 4, with several lanes between clock 4 and 7. Times up to 32,767 clocks ahead can be told apart from the past.

## Timing

| What | Clocks |
|---|---|
| Any instruction | one turn: 1 clock with 1 lane, 2 with 2 lanes, 4 with 4 lanes |
| `OP ... @N` | at least N clocks until the same lane's next instruction, N from 1 to 64. Not for instructions that name a label to go to (`if` `goto` `branch` `call` `waitt`), nor for `sleep` and `ret`. A label in front of the line does not matter |
| `ld`, `st` | two turns, or 3 clocks with 1 lane |
| `host KIND X Y` (two values) | at least 2 clocks |
| `loop` | one turn, once. Going back to the top is free |
| Input pin changes on clock t | instructions see it from clock t + 2, and `edge` and `when` give t + 2. So an instruction on clock c sees the wire of clock c - 2, also with `samplet P A` and c = A |
| An instruction drives a pin on clock t, `drivet` too | the wire has the new level from clock t + 1, and the chip itself sees it from clock t + 3 |
| `wait P V`, then `drive Q V` | the `drive` issues 3 clocks after the input changed with 1 lane, 3 to 4 with 2 lanes, 3 to 6 with 4 lanes. On the wire it is one clock more |
| A wait ends on clock t (`wait` `waitt` `change` `until` `samplet` `drivet`) | the lane goes on with its first turn after t. So after `until A` nothing happens on clock A itself |
| A word from the host is complete on clock t | `take` finds it from clock t + 1. Of several waiting lanes, the one whose turn comes first gets it |
| `when A`, `add A N`, `drivet Q V A` | drives exactly N + 2 clocks after the input changed, and on the wire it is N + 3, if N is at least 3 with 1 lane, 6 with 2 lanes, 12 with 4 lanes. With a smaller N the `drivet` may be issued too late: it then drives at once and sets the *late* mark |
| `when A`, `add A N`, `samplet Q A` | reads the level that wire Q had exactly N clocks after the input changed. Both are seen with the same delay, so add plain bit lengths without a correction. The same smallest N |

So use `samplet` and `drivet` for anything that must be exact. They act on the named clock by themselves, whoever's turn it is. Keep the time of the next event in a register and add whole bit
lengths to it, so errors cannot add up. The instruction must be issued before its clock. If it is late it acts at once and sets the lane's *late* mark, which the host can read.

## Instructions

`P` pin, `V` level (0, 1, or Z when driving), `R` register, `X` register or number up to 4095, `N` number, `L` label. A label stands before an instruction and ends in a colon,
as in `again: wait rx 1`. One may also stand at the very end: a lane that goes there stops. Where it is used, it has no colon. Numbers may be written `0x1F`. Text after `;` is a comment.

| Pins | |
|---|---|
| `drive P V` | drive the pin now |
| `drivet P V R` | drive it on clock R. Waits until then |
| `sample P` | keep the pin's level as the last bit |
| `in P` | the same, and shift it into `S` from the right |
| `samplet P R [V]` | sample on clock R. Waits until then. With V, go on only once the pin is V, at that clock or later |
| `wait P V` | wait until the pin is V |
| `waitt P V R L` | the same, but go to L if it has not happened by clock R. If the pin becomes V on clock R itself, that still counts. With a clock that has passed, `waitt` and `until` go on at once, without setting the *late* mark |
| `change P` | wait until the pin differs from the last bit |
| `edge R P` | clock of the pin's newest change |
| `when R` | clock on which this lane's newest wait for a pin ended. Use it within 15 clocks. If the pin already had the level, that is the clock of the wait and not of the change: ask `edge R P` then. After a `waitt` that ran out of time it is of no use |
| `load8 BITS` | eight bits for `shift`, for example `load8 10110100` |
| `shift P [open]` | send the next of them, leftmost first, then zeros. With `open`, a one lets the pin go instead of driving it |

| Numbers and flow | |
|---|---|
| `set R N` | any 16-bit number |
| `mov` `add` `sub` `and` `or` `xor R X` | R = R op X |
| `shl` `shr R X` | shift by the low 4 bits of X |
| `mask R X` | R = 1 << X, where only the low 4 bits of X count |
| `now R` | the clock on which this instruction issues |
| `until R` | wait until clock R |
| `sleep N` | N clocks, up to 4096, until the next instruction |
| `if R OP X L` | go to L if true. OP is `==` `!=` `<` `>=` (unsigned) or `&` (a bit in common) |
| `goto L`, `branch 0 L`, `branch 1 L` | go to L always, or if the last bit is 0 or 1 |
| `loop N M` | run the next N instructions M times, N up to 15, M up to 256. They may wait, but not jump. No loop inside a loop |
| `call L BITS`, `ret 0`, `ret 1` | call with eight bits for `shift`, or `00000000` if the routine does not need them. `ret` goes back if the last bit matches. Otherwise it goes on and forgets the call: a second `ret` then just goes on, and a new `call` is allowed. One level only |

| Memory and messages | |
|---|---|
| `ld R X N`, `st R X N` | read or write data word X + N, X a register or 0. The address wraps at 256. The assembler refuses a fixed address that lies inside the program, but it cannot check one from a register: see *Easily missed* |
| `get R N`, `put R N` | R = shared[N], shared[N] = R. A write is seen from the next clock on |
| `post R N` | set bits in shared register N: shared[N] = shared[N] OR R. `put` replaces the whole value, `post` only adds ones. Any number of lanes may post on one clock, and nothing is lost |
| `take R` | the next 16-bit word from the host for this group. Waits for one. The only instruction that waits for the host |
| `host KIND [X [Y]]` | send the host a record: a kind, up to two 16-bit values (X, and Y from a register), the clock on which `host` is issued, group and lane. Kinds are `byte start stop timeout error eop mask` and mean what you like. A number for X goes up to 255 |

Running off the end stops a lane. A lane that does something illegal stops, sets a mark for the host and leaves the pins as they are. The others carry on.

## Two lanes, one thing

- One instruction changes one pin. To change two pins on the same clock, let two lanes use `drivet` with the same clock. A protocol on two rails needs a lane for each.
- If two lanes drive one pin on the same clock, the lower group wins, then the lower lane.
- No instruction waits for a shared register. The lane that needs the value asks again and again: `poll: get A 0`, then `if A == 0 poll`. The other lane puts all other values first and the one that is
  asked for last, never as 0, and clears it only when it has surely been seen, for example when the pin shows that the other lane has begun.
- Values put or posted into one shared register on the same clock are combined with OR. If one of them is a `put`, the old value goes. The host's writes count as `put`.
- Each group can have four records waiting for the host. A fifth is lost and sets a mark, but the lane is not held up. A host that reads one byte per clock empties a record in 5 to 7 clocks.
  A record that arrives on the very clock on which the host reads the last byte of a full queue's oldest record is still lost.
- The host gets one record from each group in turn. Records of one group come in the order in which they were made. Records of different groups need not: if the host reads more slowly than
  the lanes write, a later record of one group can come before an earlier one of another, for example a STOP before the last bytes when a lane of another group tells the STOP. Nothing is lost
  by that. Every record carries its clock, and `host.in_order(records)` sorts by it. The clock begins again every 65,536 clocks, so this is right only if fewer than 32,768 clocks lie between
  the making of the earliest and of the latest record that are sorted together. From 32,768 on the order is not guaranteed. A program whose host needs the order under all conditions sends all its records from one group.

## The host

The host talks to the chip over `ui` (bytes in), `uo` (bytes out) and the wire `uio[7]`. `chip/asm.py` makes the image of a program, and `chip/host.py` the bytes that load it, send words and write
shared registers. Before anything else the host resets the chip: `rst_n` low for at least the time of 3 clocks. There are two ways to send bytes:

- **Slow host**, for any board. Hold `ui` at 03 and `uio[7]` low while reset ends: from at least 2 clocks before its end until at least 4 clocks after it. From then on a byte counts once each time `uio[7]` changes. Put the byte on `ui` before the
  change, keep it for 4 clocks, and leave at least 5 clocks between changes. There is no upper limit, and the host's clock need not match the chip's.
  These times and the length of reset are counted in periods of the chip's clock, so keep that clock at one speed during reset and while a slow host talks. With a clock that changes,
  count with its longest period (`chip/tests/rules.sv` cannot check that, and says `clock_changed`).
  The answer to E0 or F0 + g is on `uo` from 4 clocks after the change, and stays there until the next E0 or F0 + g.
- **Fast host**, one byte on every clock of the chip, in step with it. `uio[7]` says what the byte on `ui` is: low for a command, high for data. With nothing to say the host sends 00 with
  `uio[7]` low. A data byte may have any value, also that of a command. While reset ends the host has 00 on `ui` and `uio[7]` low: from at least 1 clock before its end until at least 1 clock after it.
  That is the simple way. 01 and 02 are allowed on those clocks too, and no other byte is: "While reset ends" below.

| Fast | Slow | |
|---|---|---|
| 01 | 81 | stop all lanes, let go of all pins |
| 10, image, 02 | 90, image, 82 | load and start. Refused if the image is incomplete |
| 60 | E0 | next byte of the records, 0 if none is waiting: kind, group and lane, then the clock (2 bytes), then one or two values (2 bytes each) |
| 70 + g | F0 + g | status of group g: bit 0 still running, 1 room for a word, 2 a record was lost, 3 a timed instruction came late, 4 a lane did something illegal |
| g, low, high as data | g, low, high | a word for `take` in group g, only while its place is empty: ask for the status, and send the word if it shows room |
| 10 + n, low, high as data | 10 + n, low, high | write shared register n |

**On Tiny Tapeout's demo board**, `chip/board.py` is the host. Its first lines say how to use it.

`python3 chip/bringup.py --save FILE` writes a set of first programs for a new chip, with the bytes to send and the bytes that must come back. They use every instruction except `take`, all lanes,
all data words and all pins, and need nothing connected to the pins. `--conversations FILE` writes three more steps, to run after them without a reset: the host writes the shared registers
and sends words after the start, each word when the status shows room, and the lanes `take` them and tell what arrived. The file says which bytes of the answer are clocks and do not count. `--board FILE` writes both for
`chip/board.py`. Its first line has the number of steps and the SHA-256 of all the lines after it. The board reads the whole file before it sends anything, and refuses it if the text of these lines is
not the one that was written. It checks them once more as it plays them. If they are not the same then, the check ends in an error and not in a verdict about the chip.

A slow host has no wire to tell a command from data. Its commands have the top bit set, and the chip looks at that bit only where a section or a message may begin. Inside one, every byte is
data. So a slow host that loses count in the middle of a message cannot be understood any more, because 81 may then be data. It has to use the reset wire and begin again.

**What the chip does not check.** Two sets of proofs, `evals/formal`, compared the chip with this page for every host, also one that does what no host should. In these places the chip relies on
the host. `chip/tests/rules.sv` watches a running chip for each of them, to the picosecond for a slow host. In the conversations of `chip/tests/test_rules.py`, `chip/board.py` and the bytes that
`chip/host.py` makes keep to all of them. `chip/host.py` only makes bytes: when to send them and when to look at `uo` is up to the program that uses it, and the watcher sees only what goes into the chip.

- **Command 03 only while reset ends.** As data, 03 is a byte like any other. As a command later on, it throws away the beginning of a section and keeps the bytes of a word that were already sent,
  so the next section is cut in the wrong place, and an image whose program was cut short can then be started (I-076).
- **`uio[7]` stays low while reset ends.** If it is high on the last clock of reset and low before and after, the chip counts two bytes that nobody sent, and the slow host's first byte is lost. If it
  is high until reset ends, the chip takes the way in two clocks late, and misses a 03 that is gone by then (I-072). A `uio[7]` that falls exactly 2 clocks before the end of reset, on a clock
  edge, is within the rule and can still reach the chip one clock late. The chip then becomes slow one clock later, and nothing is lost (I-117).
- **Reset lasts at least 3 clocks**, in time: 3 periods of the clock from when reset begins to when it ends, wherever the clock's edges fall in it. One edge that sees reset stops
  the chip, but a record of the run before can still be read on the next clock, and the level that a pin was last driven to stays. Two edges leave neither. An edge close to the
  beginning or to the end of reset may or may not see it, and only a reset of 3 periods is sure of two edges that do (I-097, I-109).
- **While reset ends a fast host sends 00, 01 or 02**, with `uio[7]` low: on the last clock that sees reset and on the first one after it. The chip takes the reset wire as it is, with
  no synchroniser. If a board lets go of reset close to a clock edge, some registers can see reset on that clock and others not. With 00, 01 or 02 on that clock
  every register comes out the same either way, so nothing is left of it. With the slow way in the chip becomes slow on that clock or on the next one, and from then on it is the same
  either way, long before a slow host's first byte. With 10 or a data byte on that clock the chip can keep half of what was sent
  (`evals/formal/claude/release.py`, I-096). The rule allows less than the chip survives: the same proof holds for every command but 10, 03 and 70 to 72, so for
  60 and for the commands that do not exist as well. Only 00, 01 and 02 are allowed all the same, and `chip/tests/rules.sv` names every other byte (I-144). A host that is out of step with the clock cannot know which edge that is: the edge that it takes for the last one in reset may already
  see the end of it. So the byte before counts as well. A host that leaves 03 there and then sends 00 gets a slow chip if that edge sees the end of reset, and a fast one if not (I-115).
  Every image of `chip/host.py` begins with 01, and 00 before it is what a fast host sends with nothing to say.
- **01 before a new image, also when every lane has ended** and the status says that nothing runs. Once a 02 has started the chip, it ignores 10 until 01 or reset, and takes the bytes of the
  image that follows for words and shared registers (I-075). Before 02, another 10 begins the image again. A 02 that starts nothing, because the image was not complete, ends that image
  all the same: the next one begins with a new 10 and needs no 01 (I-104).
- **A fast host waits one clock after 01** before it reads or asks. On that one clock "still running" is already 0, and the records and the rest of the status are still those of the run
  that ended (I-074). After reset there is no such clock to wait for: the first one is taken by 00, 01 or 02 anyway.
- **A word only while its place is empty.** A group keeps one word from the host until a lane takes it. That is the rule, and the status is how a host knows: it shows room while the
  place is empty. Only the host fills the place, so room does not go away by itself: a host that saw room in the status, and has sent that group no word since, is safe. So is the first
  word for a group after a start, because a stop empties the place. A host that knows in another way that the last word was taken, as our tests in step with the model do, keeps the
  rule without asking (I-127). What the chip does with a host that does not keep it is decided
  on the clock on which the chip takes the first byte of the next word, which for a slow host is 2 to 3 clocks after the change of `uio[7]`. If the place is still full then, the new
  word takes the place of the old one, unless a lane takes the old one no later than on the clock of the third byte. A host that saw no room and sends all the same can be lucky,
  because a lane may take the old word just in time. `chip/tests/rules.sv` names the first and cannot see the second: it does not know what the host looked at (I-085, I-103, I-112).
- **Only the bytes of the table.** Of the first byte of a section or message the chip looks at the low six bits, so 40 is taken for 00. Of the number of a shared register it looks at three bits, so
  18 is taken for 10. It takes 21 to 2F for the settings too, and does not look at their address and count. A section for a memory that does not exist, 03 to 0F, is counted to its end and thrown
  away. A section 10 to 1F or 30 to 3F never ends by itself: a fast host ends it with 10, 02 or 01, a slow host only with reset, because in the middle of a section every byte of a slow host is
  data. A command that the table does not have does nothing, and 73 to 77 show a status of 00 (I-077, I-092).
- **A fast host takes a byte on the clock of its 60.** Between reads `uo` already shows the byte that the next 60 will take, and the status while the command 70 + g is on `ui`. A data byte of that value does not ask (I-107). Before the first byte of a record,
  that byte can still become the first of another record, when a group that is nearer to its turn gets one. Inside a record it cannot. No record is changed or lost by it (I-078).
- **01 lets go of the pins at once, and the chip remembers the level of a pin that it drove** until the next 01, reset or settings. Nothing is driven with it (I-073).

## Try it

    python3 chip/run.py chip/examples/uart_receive.txt --chip

The runner plays a program against inputs that you write down, prints every pin change and record, and with `--chip` checks the Verilog on every clock. Its file format is at the top of
`chip/run.py`. These examples are part of the tests:

| File | Shows |
|---|---|
| `square_wave.txt` | a loop that costs nothing |
| `uart_transmit.txt` | words from the host, one schedule for all edges |
| `uart_receive.txt` | exact samples from one of four lanes, rejecting a glitch |
| `spi_target.txt` | following someone else's clock, sending and receiving at once |
| `reset_and_presence.txt` | a wire that is only pulled low, measuring a pulse, time limits |
| `crc8.txt` | a checksum |
| `two_groups.txt` | two programs working together |
| `table.txt` | data loaded with the program, one row per lane |

A partner that reacts to what the chip does cannot be written down in advance. `python3 chip/examples/partner.py` shows how to write one in Python, and plays the result on the Verilog too.
A wire that nobody drives has no certain level, unless a resistor pulls it. Give it a random 0 or 1 on every clock, so that a program that listens to it by mistake is found.

### From Python

A program is a list of up to three groups. Each is a text, or `(text, lanes)`, or `(text, lanes, {data address: word})`.

```python
from arch.lanes import Lanes
from chip.cosim import compare

chip = Lanes(("rx", "tx"), most=4, together=True)       # names for the pins, from uio[0] up
chip.load([("wait rx 0\nwhen A\nhost byte A", 1, {})])
for clock in range(100):                                # call number n of step(1), from 0, is clock n
    chip.drive({"rx": "1" if clock < 40 else "0", "tx": "1"})      # the levels on the wires now. Only 0 and 1
    did = chip.step(1)                                  # {"rx": "Z", "tx": "Z"}: on the wires from the next clock on
print(chip.host)                                        # [(44, 'byte', 42)]: clock on which `host` was issued, kind, value
print(chip.faults, chip.full, [lane.late for lane in chip.contexts])      # all empty, None or False if nothing went wrong
```

`compare(program, levels)` plays the same on the Verilog and raises an error on the first clock that differs. There the pins are called p0 to p6, and `levels` has a list of seven numbers for each clock.
`evals/pins.py` joins a chip, partners and pull-ups on shared wires.

## Recipes

- **Turn a byte round**, from `A` into `B`, so that the first bit received becomes the lowest: `set B 0`, `loop 5 8`, then `shl B 1`, `mov S A`, `and S 1`, `or B S`, `shr A 1`.
- **Send a word at exact clocks.** The word in `S` with a 1 above its top bit, the clock of the first bit in `A`, bits of 64 clocks, lowest bit first:
  `bit: if S & 1 one`, `drivet P 0 A`, `goto next`, `one: drivet P 1 A`, `next: add A 64`, `shr S 1`, `if S != 1 bit`.
- **Two wires on the same clocks**, such as a select wire and data. Two lanes run the same lines, and the lane number in `B` says who drives what: `wait P 0`, `when A`, `add A 40`, `if B == 1 other`,
  `drivet Q 0 A`, `goto on`, `other: drivet R 0 A`, `on: sleep 1`.
- **Send a frame on several wires.** One lane for each wire. One lane works out the start clock and shares it, then a go word that is never 0. Each lane adds the bit lengths to its own copy of the clock. The data lane
  shares the end clock as soon as it knows it, and all lanes let go with `drivet P Z` on that clock.
- **Receive until a select wire ends the frame.** `waitt SEL 1 A more` waits for the end until clock A, the middle of the next bit. `goto end` follows it, and `more: in DATA` takes the bit.
- **Look a check up.** If every bit changes the check by a fixed pattern, as in XOR sums and CRCs, then a data word for each group of bits holds their share, and `xor` joins the shares. Faster than working it out bit by bit.
- **Take a decision before the last bit.** Work out a check while bits still arrive, and keep its intermediate value in a register or in data.

## Easily missed

- **Leave time for the way.** Pads, the paths to them and cables delay a signal on its way out and an answer on its way in, together by about one clock on Tiny Tapeout and more with long cables. So answer before the last
  moment that a protocol allows. And when one lane has to follow another, pass the time through a shared register (`put`, `get`, then `drivet`) instead of watching the pin that the other one drives.
- Every `X` is a number up to 4095, also in `if`, `or` and `and`. Only `set` takes 16 bits. Put larger numbers in a register, or test the top bit with `shr`.
- `shift` only sends bits that stand in the program. To send a register, test its bits with `if R & 1`, as in `uart_transmit.txt`.
- After `change P` the last bit is still the old one. Sample again before the next `change`.
- A pulse shorter than one clock can go unseen. Two changes within a few clocks leave only the newest in `edge`.
- A pin that you drive can be read back like any other: after `drivet P 0 A` a `sample` on clock A + 3 is the first to see it.
- **The chip does not protect a program from its own data.** With more than 127 instructions, a data address from a register that goes past the room above reads or overwrites instructions, and no fault is reported.
  The model stops with an error when that happens, so run such programs there with the largest addresses they can reach.
- A pin that is let go keeps the level it last drove, unseen. When it next drives the other level, the old one may show for an instant while the driver turns on: less than a
  nanosecond at the edge of our circuit, by the wires of the layout. Pads, the paths to them and cables add delays that we have not measured.
  This can only matter on a wire that already has the new level, for example `drive P 1` onto a wire that a resistor holds high, after the chip last drove a 0. Pull such wires low or let them go, but do not drive them high.
- `samplet` keeps the level as the last bit but does not shift it into `S`. To collect bits at exact clocks, use `until A` and then `in P`, which with one lane samples on clock A + 1.
- `edge` gives 0 as long as the pin has not changed since the start. The chip drives nothing before the start, also not the levels that an image asks for. So a pin that is connected to nothing may
  have floated at 0 or at 1, and its first drive counts as a change or not. Let no result depend on that.
- `edge` keeps its value until the pin changes again, however long that takes. It also counts changes that the chip made itself.
- Only `sample`, `in` and `samplet` change the last bit. Waits do not.
- `ret` looks at the last bit too. If a lane samples inside a routine and always wants to go back, let it sample a pin whose level is certain just before:
  a select wire that is low during a frame and then `ret 0`, or a wire that a resistor holds high and then `ret 1`.
- An address above the room for data reaches the program. The assembler refuses to load data there and the model stops with an error, but the chip itself would read or overwrite an instruction.
- A data word that was not loaded starts at 0 if the group uses data at all.
