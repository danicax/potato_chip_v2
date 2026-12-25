"""Would the tests of the host watcher notice a watcher that is wrong?

chip/tests/rules.sv is changed in one place at a time, and chip/tests/test_rules.py must then fail. The changes: each report taken out, each limit
one clock shorter and one longer, each comparison of two instants with and without "or equal", each part of a condition dropped, each count
stuck, each rule asked of fast hosts only and of slow hosts only (I-099), the top bit of a byte not looked at (I-125), and what the fourth
review found or made necessary: one line for several resets, a reset judged before the clock edge of its instant, the way in one clock
late, a clock that changes its speed, the byte in each line. From the fifth review: reset taken at a clock edge as the simulator
happens to show it, a first edge at time 0, the byte of a reset that waits, the byte of the first clock's line, times kept in 32 bits,
six bits of a byte, and the counts around the way in and of records of kind 0. From the seventh and
the eighth: every time that the watcher declares in 32 bits, every comparison of a byte with a number and every byte put into a register
without the top bit, found in the text of rules.sv by `narrow`, and a 03 that waits during a second reset. Then the two hosts are changed instead: one that does not write the
shared register, one that sends another word, one that does not look for room. A change that no test notices is printed with SURVIVED, and the exit code is 1.
A test that only falls over under a change, without an assertion that fails, is no evidence: such a change counts as not noticed. Three
changes cannot matter, and SAME below says why. They must pass every test, and are printed with "the same, as it must be". The exit code is also 1 if a test fails with the watcher as it is.

    python3 -B -m chip.tests.rules_controls            27 to 56 minutes. Output saved in chip/tests/rules_controls.txt
    python3 -B -m chip.tests.rules_controls --one FILE the tests against this copy of rules.sv: prints the names of those that fail

Level: RTL. This says how sharp the tests are, and nothing about the chip."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from chip import board, host
from chip.tests import test_rules

TAG = "if (first_byte && run && ui[5:4] == 0) for (g = 0; g < 3; g = g + 1) if (ui[3:0] == g && waits[g]) say"
SWAPS = [
    # (what it does to the watcher, old text, new text). Each old text occurs exactly once
    ("a read is looked for on every clock, not only after 01", "if (was_clear && fresh && (`CHIP.reads", "if (fresh && (`CHIP.reads"),
    ("only a read counts after 01, not a question", "(`CHIP.reads || `CHIP.asks)) say", "`CHIP.reads) say"),
    ("only a question counts after 01, not a read", "(`CHIP.reads || `CHIP.asks)) say", "`CHIP.asks) say"),
    ("a question on the pins counts after 01, whether the chip takes it or not (I-108)", "was_clear && fresh && (", "was_clear && ("),
    ("02 on the first clock is named", "!(command && code <= 8'h02 && safe_before)", "!(command && code <= 8'h01 && safe_before)"),
    ("04 on the first clock is let through", "!(command && code <= 8'h02 && safe_before)", "!(command && code <= 8'h04 && safe_before)"),
    ("data 00 to 02 on the first clock are let through", "!(command && code <= 8'h02 && safe_before)", "!(code <= 8'h02 && safe_before)"),
    ("the last clock of reset is not looked at (I-115)", "code <= 8'h02 && safe_before)", "code <= 8'h02)"),
    ("uio[7] is not looked at on the last clock of reset", "safe_before = pin === 1'b0 && ui <= 8'h02;", "safe_before = ui <= 8'h02;"),
    ("03 on the last clock of reset is let through", "safe_before = pin === 1'b0 && ui <= 8'h02;", "safe_before = pin === 1'b0 && ui <= 8'h03;"),
    ("02 on the last clock of reset is named", "safe_before = pin === 1'b0 && ui <= 8'h02;", "safe_before = pin === 1'b0 && ui <= 8'h01;"),
    ("a good byte anywhere in reset makes up for the last one", "safe_before = pin === 1'b0 && ui <= 8'h02;", "if (pin === 1'b0 && ui <= 8'h02) safe_before = 1;"),
    ("the first clock's rule is asked on every clock", "was_reset && ui != 8'h03 && !(command", "ui != 8'h03 && !(command"),
    ("03 as data on the first clock is named twice", "was_reset && ui != 8'h03 && !(command", "was_reset && !(command"),
    ("a reset is measured from the start of the run, not from its own beginning", "        if (reset !== 1'b0 && reset_then === 1'b0) began = $time;\n", ""),
    ("a reset is measured in the edges that saw it (I-109)", "waiting.push_back($time - began);", "waiting.push_back(((edge_at > began ? edge_at - began : 0) / (period ? period : 1) + 1) * period);"),
    ("only the last of the resets that wait for the period gets a line (I-119)", "            waiting.push_back($time - began);", "            waiting.delete();\n            waiting.push_back($time - began);"),
    ("a reset is judged the moment it ends, before a clock edge at that instant has told its period (I-118)", "            waiting.push_back($time - began);", "            waiting.push_back($time - began);\n            width();"),
    ("03 on the second clock is named after a way in by the manual too (I-117)", " && !(was_first && entering)) say", ") say"),
    ("03 is let through on any later clock once the host has asked for the way in", "!(was_first && entering)", "!entering"),
    ("03 on the second clock is let through whoever sent it", "!(was_first && entering)", "!was_first"),
    ("a clock that changes while reset is on is not named", "(reset_before !== 1'b0 || released > edge_at || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say", "(released > edge_at || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say"),
    ("a clock that changes in the period in which reset ends is not named", "(reset_before !== 1'b0 || released > edge_at || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say", "(reset_before !== 1'b0 || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say"),
    ("a clock that changes for a host that asked for the way in and did not get in is not named", "(reset_before !== 1'b0 || released > edge_at || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say", "(reset_before !== 1'b0 || released > edge_at || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say"),
    ("a clock that changes on the edge that sees the slow way in is not named (I-147)", "|| slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say", "|| slow)) say"),
    ("a 03 that waits on ui during a second reset counts as the slow way in for the clock's speed (I-177)", "(was_reset && reset === 1'b0 && ui == 8'h03)))", "(was_reset && ui == 8'h03)))"),
    ("a clock that changes for a chip that turned slow unasked is not named", "(reset_before !== 1'b0 || released > edge_at || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say", "(reset_before !== 1'b0 || released > edge_at || entering || (was_reset && reset === 1'b0 && ui == 8'h03))) say"),
    ("a clock that changes is named for a fast host long after reset too", " && (reset_before !== 1'b0 || released > edge_at || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say", ") say"),
    ("the first period of a run counts as a change of the clock", "if (timed && $time - edge_at != period", "if ($time - edge_at != period"),
    ("reset at a clock edge is taken as the simulator shows it there, and not as it was before that instant (I-130)", "(reset_before !== 1'b0 || released > edge_at || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say", "(reset !== 1'b0 || released > edge_at || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say"),
    ("a reset that ended at the instant of the edge before counts for the period after it (I-130)", "(reset_before !== 1'b0 || released > edge_at || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say", "(reset_before !== 1'b0 || released >= edge_at || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say"),
    ("a first clock edge at time 0 is not taken for an edge (I-131)", "        if (edged) begin", "        if (edge_at != 0) begin"),
    ("a reset that waits for its verdict shows the byte that is on ui when the verdict comes (I-132)", "            what = waiting_ui.pop_front();\n            if (waiting.pop_front()", "            void'(waiting_ui.pop_front());\n            if (waiting.pop_front()"),
    ("the first clock's line always shows the byte of that clock (I-133)", "earlier = command && code <= 8'h02;", "earlier = 0;"),
    ("the first clock's line always shows the byte of the last clock of reset", "earlier = command && code <= 8'h02;", "earlier = 1;"),
    # Times in 32 bits and bytes without their top bit are not listed here: `narrow` finds them in rules.sv. These three it cannot find
    ("the length of a reset that waits for its verdict is kept in 32 bits (I-181)", "waiting.push_back($time - began);", "waiting.push_back(($time - began) & 64'hffffffff);"),
    ("the number of the clock of a line that waits is kept in eight bits (I-181)", "integer later_clock = 0;", "reg [7:0] later_clock = 0;"),
    ("the byte of a reset that waits for its verdict loses its top bit", "waiting_ui.push_back(ui_then);", "waiting_ui.push_back({1'b0, ui_then[6:0]});"),
    ("the changes of a host are kept for as long as it talks (I-182)", "else if (first_due) begin", "else begin"),
    ("a word for a group has room unless the top two bits of its first byte are 0 (I-139)", "first_byte && run && ui[5:4] == 0", "first_byte && run && ui[7:4] == 0"),
    ("a line about a data byte shows six bits of it (I-139)", "        what = ui;", "        what = is_data ? {2'b00, ui[5:0]} : ui;"),
    ("uio[7] that moved after reset and before the first clock is not held against one that was high in reset (I-141)", "if (free_pin !== 1'b0 || free_pin_at + 2 * period > released) say", "if (pin_early == 0 && (free_pin !== 1'b0 || free_pin_at + 2 * period > released)) say"),
    ("all the changes between the end of reset and the first clock get one line (I-141)", "for (k = 0; k < ui_early + pin_early; k = k + 1) begin", "for (k = 0; k < ((ui_early + pin_early) != 0); k = k + 1) begin"),
    ("the changes of ui between the end of reset and the first clock are not told", "for (k = 0; k < ui_early + pin_early; k = k + 1) begin", "for (k = 0; k < pin_early; k = k + 1) begin"),
    ("the changes of uio[7] between the end of reset and the first clock are not told", "for (k = 0; k < ui_early + pin_early; k = k + 1) begin", "for (k = 0; k < ui_early; k = k + 1) begin"),
    ("each change before the first clock shows the byte of the first clock (I-149)", "                what = change[7:0];\n", ""),
    ("the changes before the first clock are told with the latest first", "                change = early[k];", "                change = early[ui_early + pin_early - 1 - k];"),
    ("what moved before the end of a reset is held against the next one", "            pin_early = 0;\n            ui_early = 0;\n", ""),
    ("the wires at the end of reset are taken as they are when the next thing happens", "if (freed) keep(pin_then, ui_then);", "if (freed) keep(pin, ui);"),
    ("ui need not be 03 when reset ends, as long as it did not move", "if (free_ui != 8'h03 || free_ui_at", "if (free_ui_at"),
    ("a data byte 01 counts as a stop (I-125)", "was_clear <= reset === 1'b0 && command && code == 8'h01;", "was_clear <= reset === 1'b0 && fresh && code == 8'h01;"),
    ("a line shows the byte that ui has when the next instant begins", "            what = ui_then;", "            what = ui;"),
    ("a line about a clock shows the byte of the instant before", "        seen();\n        what = ui;", "        seen();"),
    ("the byte of an instant is not kept", "            ui_at = $time;\n            ui_then = ui;", "            ui_at = $time;"),
    ("the first clock of a run counts as one after reset (I-114)", "reg was_reset = 0, was_clear = 0;", "reg was_reset = 1, was_clear = 0;"),
    ("what changes while reset begins is judged like anything else", "            if (reset_then === 1'b0) begin", "            if (1) begin"),
    ("what changes in reset is judged, and nothing else", "            if (reset_then === 1'b0) begin", "            if (reset_then !== 1'b0) begin"),
    ("an instant is judged with reset as it is when the next one begins", "            if (reset_then === 1'b0) begin", "            if (reset === 1'b0) begin"),
    # The watcher looks at all three wires whenever it is woken, and once at the start (found with Astra's older replays, after the fifth review)
    ("the block for the clock does not look at the wires: each is read when the simulator gets to its change", "        seen();\n        what = ui;",
     "        if ($time != instant) begin\n            judge();\n            reset_before = reset_then;\n            instant = $time;\n        end\n        what = ui;"),
    ("the watcher does not look at the start by itself", "    initial seen();\n", ""),
    ("a change of ui alone does not wake the watcher", "always @(reset or ui or pin) seen();", "always @(reset or pin) seen();"),
    ("a change of uio[7] alone does not wake the watcher", "always @(reset or ui or pin) seen();", "always @(reset or ui) seen();"),
    ("a change of reset alone does not wake the watcher", "always @(reset or ui or pin) seen();", "always @(ui or pin) seen();"),
    ("every look at ui counts as a change of it", "        if (ui !== ui_then) begin", "        if (1) begin"),
    ("every look at uio[7] counts as a change of it", "        if (pin !== pin_then) begin", "        if (1) begin"),
    ("the end of a reset is put down again at every look", "        if (reset === 1'b0 && reset_then !== 1'b0) begin", "        if (reset === 1'b0) begin"),
    ("an unknown reset that becomes 0 is no end of a reset", "        if (reset === 1'b0 && reset_then !== 1'b0) begin", "        if (reset === 1'b0 && reset_then === 1'b1) begin"),
    ("ui is not looked at when the host is getting in", "if (entering && instant < released + 4 * period) say(\"way_in_short\");\n                        else if", "if"),
    ("the strobe is not looked at when the host is getting in", "if (entering && instant < released + 4 * period) say(\"strobe_at_entry\");\n                        else if (slow) begin", "if (slow) begin"),
    ("ui may not move after the way in, before any change", "else if (counted && instant < pin_last", "else if (slow && instant < pin_last"),
    ("a change of a fast host's uio[7] counts as a byte", "if (pin_moved && slow) counted = 1;", "if (pin_moved) counted = 1;"),
    ("a change in reset is forgotten", "            if (pin_moved) pin_last = instant;", "            if (pin_moved && reset_then === 1'b0) pin_last = instant;"),
    ("an instant is never over", "        if ($time != instant) begin", "        if (0) begin"),
    ("the last instant of a run gets no verdict", "        judge();\n        while (waiting.size() != 0) begin", "        while (waiting.size() != 0) begin"),
    ("the wires are not looked at once more when the run ends (I-150)", "    final begin\n        seen();", "    final begin"),
    ("a word into an empty place is named", TAG, TAG.replace(" && waits[g]", "")),
    ("room is looked for in group 0 only", TAG, TAG.replace("waits[g]", "waits[0]")),
    ("a full place in any group is held against every word", TAG, TAG.replace("ui[3:0] == g && ", "")),
    ("a shared register counts as a word without room", TAG, TAG.replace(" && ui[5:4] == 0", "")),
    ("room is looked for when the last byte arrives, not the first (I-103)", TAG, "if (message && where[5:4] == 0) for (g = 0; g < 3; g = g + 1) if (where[3:0] == g && waits[g]) say"),
    ("a slow host's second word is let through (I-099)", TAG, TAG.replace("if (first_byte", "if (!slow && first_byte")),
    ("a fast host's second word is let through", TAG, TAG.replace("if (first_byte", "if (slow && first_byte")),
    ("a word is looked at whenever no image is open, not only in a run", TAG, TAG.replace("first_byte && run", "first_byte && !`CHIP.image")),
    ("a word before the start is named", TAG, TAG.replace(" && run", "")),
    ("73 is a known command", "code <= 8'h72", "code <= 8'h73"),
    ("72 is not a known command", "code <= 8'h72", "code <= 8'h71"),
    ("6F is a known command", "code >= 8'h70", "code >= 8'h6F"),
    ("00 is a known command for a slow host", "(code == 8'h00 && !slow)", "code == 8'h00"),
    ("00 is not a known command", " || (code == 8'h00 && !slow)", ""),
    ("01 is not a known command", "code == 8'h01 || ", ""),
    ("02 is not a known command", "code == 8'h02 || ", ""),
    ("10 is not a known command", "code == 8'h10 || code == 8'h60", "code == 8'h60"),
    ("60 is not a known command", "code == 8'h10 || code == 8'h60", "code == 8'h10"),
    ("03 on the first clock is named", "code == 8'h03 && !was_reset && !(was_first", "code == 8'h03 && !(was_first"),
    ("the way in is looked at on every clock with 03", "if (was_reset && ui == 8'h03) begin", "if (ui == 8'h03) begin"),
    ("a strobe that is high when reset has ended is not named", "if (free_pin !== 1'b0 || free_pin_at", "if (free_pin_at"),
    ("a new image is named when nothing runs", "code == 8'h10 && run) say", "code == 8'h10) say"),
    ("every record on the clock of a record of kind 0 is named", "if (record[g] && kind_zero[g]) say", "if (record[g]) say"),
    ("kind 0 is named for a group that hands over nothing", "if (record[g] && kind_zero[g]) say", "if (kind_zero[g]) say"),
    ("several records of kind 0 on one clock get one line (I-142)", "for (g = 0; g < 3; g = g + 1) if (record[g] && kind_zero[g]) say", "say"),
    ("kind 0 is not looked for in group 0", "|(record & kind_zero)", "|(record[2:1] & kind_zero[2:1])"),
    ("kind 0 is not looked for in group 1", "|(record & kind_zero)", "|(record & kind_zero & 3'b101)"),
    ("kind 0 is not looked for in group 2 (I-111)", "|(record & kind_zero)", "|(record[1:0] & kind_zero[1:0])"),
    ("section 03 is allowed", "`CHIP.image && !(ui <= 8'h02", "`CHIP.image && !(ui <= 8'h03"),
    ("section 02 is not allowed", "`CHIP.image && !(ui <= 8'h02", "`CHIP.image && !(ui <= 8'h01"),
    ("section 21 is allowed", "ui == 8'h20)) say", "ui[7:1] == 7'h10)) say"),
    ("60, A0 and E0 are taken for the settings, as the chip does (I-111)", "ui == 8'h20)) say", "ui[5:0] == 6'h20)) say"),
    ("the settings are not allowed", " || ui == 8'h20)) say", ")) say"),
    ("message 03 is allowed", "run && !(ui <= 8'h02", "run && !(ui <= 8'h03"),
    ("message 02 is not allowed", "run && !(ui <= 8'h02", "run && !(ui <= 8'h01"),
    ("message 18 is allowed", "ui <= 8'h17)", "ui <= 8'h18)"),
    ("message 17 is not allowed", "ui <= 8'h17)", "ui <= 8'h16)"),
    ("message 0F is allowed", "ui >= 8'h10 &&", "ui >= 8'h0F &&"),
    ("message 10 is not allowed", "ui >= 8'h10 &&", "ui >= 8'h11 &&"),
    ("a message's tag is looked at when nothing runs", "first_byte && run && !(ui <= 8'h02", "first_byte && !`CHIP.image && !(ui <= 8'h02"),
    ("the settings' address is not looked at in the settings only", "`CHIP.where == 6'h20 && `CHIP.header == 1", "`CHIP.header == 1"),
    ("the settings' count is not looked at in the settings only", "`CHIP.where == 6'h20 && `CHIP.header == 2", "`CHIP.header == 2"),
    ("records on one clock count as one", "records <= records + n;", "records <= records + (n != 0);"),
    ("records are not counted", "records <= records + n;", "records <= records;"),
    ("words are not counted", "words <= words + 1;", "words <= words;"),
    ("words to a group that does not exist are counted", "where[5:4] == 0 && where[3:0] < 3) words", "where[5:4] == 0) words"),
    ("shared registers are not counted", "shares <= shares + 1;", "shares <= shares;"),
    ("reads are not counted", "reads <= reads + 1;", "reads <= reads;"),
    ("questions are not counted", "asks <= asks + 1;", "asks <= asks;"),
    ("bytes are not counted", "bytes <= bytes + 1;", "bytes <= bytes;"),
]


PLACES = 10, 27, 8                                            # in rules.sv: times that it declares, comparisons of a byte, bytes put into a register


def narrow(text, body):
    """[(what, changed text)]: each time that the watcher declares kept in 32 bits, each comparison of a byte with a number made without the top
    bit of the byte, and each byte that is put into a register put there without it. The places are found in the text of rules.sv, by the way
    in which they are written there today, and PLACES says how many there are of each kind. With another number this program stops, and
    somebody has to look: a place may be new, or gone, or written so that it is not found any more (I-203, found by Astra: one space less
    had been enough to lose a change without a word). A new place that is written in another way is not found and not reported.
    The places used to be listed by hand, and Astra found one more that was not in the list three times (I-155, I-181, I-192)"""
    out, code = [], re.sub(r"//.*", lambda m: " " * len(m.group()), text)                     # the same places, without the comments
    where = lambda m: f"line {text[:m.start()].count(chr(10)) + 1}"
    put = lambda m, new: text[:m.start()] + new + text[m.end():]
    times = [m for m in re.finditer(r"^    time (\w+ = 0(?:, \w+ = 0)*);", code, re.M)]
    for m in times:
        names = [part.split()[0] for part in m.group(1).split(",")]
        for name in names:
            rest = ", ".join(f"{other} = 0" for other in names if other != name)
            out.append((f"{where(m)}: {name} is kept in 32 bits", put(m, (f"    time {rest};" if rest else "   ") + f" reg [31:0] {name} = 0;")))
    compared = [m for m in re.finditer(r"\b(ui|code|free_ui) (==|!=|<=|>=) 8'h([0-9A-F]{2})\b", code) if m.start() > body]
    for m in compared:
        out.append((f"{where(m)}: {m.group()} without the top bit", put(m, f"{m.group(1)}[6:0] {m.group(2)} 7'h{int(m.group(3), 16) & 127:02X}")))
    kept = {"what", "ui_before", "ui_then", "free_ui"}
    stored = list(re.finditer(r"(?<!\] )\b(what|ui_before|ui_then|free_ui) = ([^;]+);", code))
    for m in stored:
        out.append((f"{where(m)}: {m.group(1)} = {m.group(2)} without the top bit", put(m, f"{m.group(1)} = 8'h7F & ({m.group(2)});")))
    code = code[body:]
    if (len(re.findall(r"(?<!\$)\btime\b", code)) != len(times) + 1 or code.count("8'h") != len(compared)                          # + 1: the queue `waiting`, in SWAPS
            or set(re.findall(r"reg \[7:0\] (\w+)", code)) != kept | {"waiting_ui"}
            or (sum(m.group(1).count("=") for m in times), len(compared), len(stored)) != PLACES):
        raise ValueError("a time, a comparison or a byte in rules.sv that `narrow` does not find")
    return out


def changes(text):
    """[(what, changed text)]"""
    out = []
    body = text.index("module host_rules;")
    reports = list(re.finditer(r'say\("(\w+)"\)', text[body:]))
    for n, m in enumerate(reports):
        at = body + m.start()
        out.append((f"report {n + 1} taken out: {m.group(1)}", text[:at] + '$write("")' + text[body + m.end():]))
    for m in re.finditer(r"(\d) \* period", text[body:]):
        at, line = body + m.start(), text[:body + m.start()].count("\n") + 1
        for step in (-1, 1):
            out.append((f"line {line}: {m.group(1)} clocks become {int(m.group(1)) + step}", text[:at] + str(int(m.group(1)) + step) + text[at + 1:]))
    for m in re.finditer(r"(instant|ui_at \+ 2 \* period|pin_at \+ 2 \* period|pin_at) (<|>) ", text[body:]):
        at, line = body + m.start(2), text[:body + m.start()].count("\n") + 1
        out.append((f"line {line}: {m.group(2)} becomes {m.group(2)}=", text[:at] + m.group(2) + "=" + text[at + 1:]))
    # each rule that is judged clock by clock, asked of fast hosts only and of slow hosts only (I-099)
    clocks = text.index("clock by clock")
    for m in re.finditer(r'^( +)if \((.*)\) say\("(\w+)"\);', text[clocks:], re.M):
        if " for (" in m.group(2):                                                       # no_room: by hand, in SWAPS
            continue
        at, line = clocks + m.start(), text[:clocks + m.start()].count("\n") + 1
        for who, guard in (("fast", "!slow"), ("slow", "slow")):
            out.append((f"line {line}: {m.group(3)} is asked of a {who} host only", text[:at] + f'{m.group(1)}if ({guard} && ({m.group(2)})) say("{m.group(3)}");' + text[clocks + m.end():]))
    out += narrow(text, body)
    for what, old, new in SWAPS:
        if text.count(old) != 1:
            raise ValueError(f"expected once in rules.sv: {old!r}")
        out.append((what, text.replace(old, new)))
    if len(reports) != len(re.findall(r'"\w+"', text[body:])) - 1:                                # every quoted name but the "w" of $fopen
        raise ValueError("a report in rules.sv that this file does not know how to take out")
    return out


# Changes that cannot matter, with the reason. They must pass every test. The reasons hold as long as every input is 0 or 1. In a simulation in
# which one is unknown (x), at least two of these copies say something else than rules.sv (I-205, found by Astra). A real host cannot do that.
SAME = {
    # way_in_short and strobe_in_reset of a fast host only were here until I-148: when the edge that sees the slow way in comes in the instant at
    # which reset ends, the way in is judged when that instant is over, and by then the chip is slow. test_a_wire_that_moves_at_the_instant_at_which_reset_ends notices both
    "first_clock is asked of a fast host only": "this is asked on the first clock after a reset that a clock edge saw (I-114), and reset makes the chip fast",
    "code >= 8'h70 without the top bit": "the same line asks for code <= 72, so the top bit is 0 there",
    "ui >= 8'h10 without the top bit": "the same line asks for ui <= 17, so the top bit is 0 there",
}
same = lambda what: next((why for name, why in SAME.items() if what.endswith(name)), None)


def failing():
    result = unittest.TestResult()
    unittest.defaultTestLoader.loadTestsFromModule(test_rules).run(result)
    name = lambda case: getattr(case, "test_case", case).id().split(".")[-1]             # a part of a test counts as the test
    failed = {name(case) for case, _ in result.failures}
    return sorted(failed | {name(case) + " (crashed)" for case, _ in result.errors if name(case) not in failed})


def one(path):
    """The tests against this copy of the watcher, in a process of its own"""
    done = subprocess.run([sys.executable, "-B", "-m", "chip.tests.rules_controls", "--one", str(path)], cwd=ROOT, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"{path}: {done.stderr[-2000:]}")
    return [line for line in done.stdout.splitlines() if line.strip()]                   # I-100: no line at all means that no test failed


def verdict(what, failed, short=5):
    """(the line to print, 1 if this change got past the tests). A test that only crashed is no evidence (I-100)"""
    real, names = [n for n in failed if not n.endswith(" (crashed)")], ", ".join(n[short:] for n in failed)
    if same(what):
        return (f"{what}: the same, as it must be: {same(what)}", 0) if not failed else (f"{what}: NOT THE SAME, noticed by {names}", 1)
    if real:
        return f"{what}: noticed by {len(real)}: {', '.join(n[short:] for n in real)}", 0
    return f"{what}: SURVIVED" + (f". No assertion failed, these only fell over: {names}" if failed else ""), 1


def blind(chip, group, word):
    for b in (group, word & 255, word >> 8):
        chip.put(b)
    return True


HOSTS = [
    ("chip/host.py does not write the shared register", host, "share", lambda register, word: []),
    ("chip/host.py sends 0000 in place of the word", host, "send", lambda group, word: [(True, group), (True, 0), (True, 0)]),
    ("chip/host.py sends the word twice", host, "send", lambda group, word: [(True, group), (True, word & 255), (True, word >> 8)] * 2),
    ("chip/board.py does not write the shared register", board.Chip, "share", lambda *a: None),
    ("chip/board.py sends the word without asking for room", board.Chip, "send", blind),
]


def main():
    if sys.argv[1:2] == ["--one"]:
        with mock.patch.object(test_rules, "RULES", Path(sys.argv[2])):
            exe = test_rules.build()
            try:
                for name in failing():
                    print(name)
            finally:
                exe.unlink()
        return 0
    text, survived = test_rules.RULES.read_text(), 0
    red = failing()
    print("the watcher as it is:", *(red or ["every test passes"]))
    if red:
        return 1
    with tempfile.TemporaryDirectory() as folder:
        todo = []
        for n, (what, changed) in enumerate(changes(text)):
            path = Path(folder) / f"rules{n}.sv"
            path.write_text(changed)
            todo.append((what, path))
        with ThreadPoolExecutor(4) as pool:
            for (what, _), failed in zip(todo, pool.map(one, [path for _, path in todo])):
                line, bad = verdict(what, failed)
                survived += bad
                print(line, flush=True)
    for what, where, name, change in HOSTS:
        with mock.patch.object(where, name, change):
            failed = failing()
        line, bad = verdict(what, failed)
        survived += bad
        print(line, flush=True)
    expected = sum(bool(same(what)) for what, _ in todo)
    print(f"{len(todo) - expected} changes to the watcher and {len(HOSTS)} to the hosts that the tests must notice, {expected} that cannot matter. {survived} not as they must be")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
