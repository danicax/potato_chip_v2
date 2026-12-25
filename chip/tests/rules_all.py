"""Do the chip's own tests talk to the chip the way the manual says?

Most of what we know about the chip comes from chip/tests, through three test benches: bench.sv, whose host is fast and in step with the
chip, wild_tb.sv, where everything happens at any time (the slow hosts), and loader_tb.sv. If a test broke a rule of the manual, it would
show what the chip does outside the manual, and a pass would say less than it seems. Here those tests run once more with
chip/tests/rules.sv next to the chip in every run of these benches (chip/cosim.py does that when CHIP_RULES names a folder). A test may
break a rule only if it is listed below with the reason. The list says, run by run, which rule is broken with which byte on ui and how
often, and how many runs of the test break exactly that. Anything else, in any run, is a failure: a mistake of another kind in another
run of the same test does not pass for the one that was meant (I-124, found by Astra). Where and when is held as well:
chip/tests/rules_on_purpose.txt has every line that a run of these tests may write, with the number of the run and the clock. A wrong
byte that is sent in another run of its test, or later in its own run, is then not what is listed. Astra showed in the fifth review why
that matters: with 82 sent after the test had looked, the list was kept, the test passed, and it no longer noticed a chip that starts on
82. It is also the widest check for false alarms that the watcher gets: thousands of ordinary runs.

    python3 -B -m chip.tests.rules_all            about half an hour. Output saved in chip/tests/rules_all.txt
    python3 -B -m chip.tests.rules_all --place    the same, and writes chip/tests/rules_on_purpose.txt from what it saw, if that is what
                                                  the list below allows. For a test that was changed on purpose: read the difference

What the numbers do not cover is printed with them (I-102): the runs that were not watched, with the reason for each kind (a chip with
another number of groups than three, a chip that was changed on purpose for a control), and the tests that have no watched run at all.
Whether a chip is the chip's own Verilog is decided by chip/cosim.py when it builds the bench, by the bytes of the files: a copy is
watched like the chip, and a chip that a test changed is not counted as the chip (I-122, I-123). A run of a bench that chip/cosim.py did
not build stops the test that makes it (I-113).
chip/tests/test_board.py and test_rules.py are not run here: their bench has the watcher in test_rules.py itself.

Every run that is watched leaves a note before it starts, and a run whose report is missing or cut short afterwards stops this program
(I-106). Level: RTL.

What this found when the slow hosts were first watched: test_loader.py began its images on the first clock after reset, which the manual
has not allowed since I-096. The slow host of test_wild.py did not always have 03 on its wires in time, when they were spread over more
time than the reset lasted. And the slow host in one test of test_corners.py changed each byte on the same clock as uio[7], and not
before it. All three were the tests' doing and are repaired. The chip did the right thing in each case."""

from collections import Counter, defaultdict
import difflib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from chip import cosim
PLACED = Path(__file__).with_name("rules_on_purpose.txt")
MODULES = ["test_loader", "test_examples", "test_cosim", "test_corners", "test_wild", "test_bringup", "test_turns", "test_long", "test_practice", "test_order"]
TABLE = {0x00, 0x01, 0x02, 0x03, 0x10, 0x60, 0x70, 0x71, 0x72}             # the commands of the manual's table, as a fast host sends them
# what a slow host sends that is no command, without F3 to F7, which are questions (I-157). 81, E0 and F0 to F2 are commands. 80 is none: a slow host says nothing by keeping still
SLOW_ODD = {0x80 | code for code in range(128) if code not in (0x01, 0x02, 0x03, 0x10, 0x60) and code >> 3 != 0x70 >> 3}


def each(rule, codes, times=1):
    """This rule, broken once (or `times` times) with each of these bytes on ui, as `kind` writes it"""
    return f"{rule} " + " ".join(f"{code:02x}" + (f"x{times}" if times > 1 else "") for code in sorted(codes))


def kind(lines):
    """What one run broke, as one text: "command_unknown 82 90x2; tag 03", or "nothing". The rules in the order of the alphabet, under each
    the bytes that were on ui, and xN where the rule was broken N times with that byte"""
    seen, by = Counter((line.split()[0], line.split()[2]) for line in lines), defaultdict(list)
    for (rule, byte), times in sorted(seen.items()):
        by[rule].append(byte + (f"x{times}" if times > 1 else ""))
    return "; ".join(f"{rule} {' '.join(codes)}" for rule, codes in by.items()) or "nothing"


# Tests that break a rule on purpose: {module.function: (why, {what a run breaks: how many runs of the test break exactly that})}.
# Every watched run of the test is in the count, also those that break nothing.
ON_PURPOSE = {
    "test_wild.test_a_host_that_lets_go_too_early_is_caught_by_these_tests": (
        "the control of the slow hosts: in six visits each of the 20 bytes of a load is held for one clock in place of four, and 55 follows it on the wires",
        {"byte_moved 55x20": 6}),
    "test_wild.test_random_words_as_a_program_disturb_nobody": (
        "programs of random words, which the assembler would not write. One of them hands over records of kind 0. The byte is what the host left on ui",
        {"nothing": 49, "kind_zero 82x4": 1}),
    "test_wild.test_the_strobe_may_be_high_while_the_chip_wakes_up": (
        "uio[7] is high while the chip wakes up, which the manual forbids: the test shows that the chip gets over it (I-046). It falls at whole thirds of a clock from 4 clocks "
        "before the end of reset to 12 after it, the end of reset among them (I-156), once at once and once 100 clocks late. Where the clock's edges fall is drawn at random, "
        "so the counts are those of this test's 51 visits: high too close to the end of reset, or low only after it, and then 03 taken as a command on up to three later clocks than the manual's",
        {"nothing": 8, "strobe_in_reset 03": 4, "slow_way_in 03; strobe_in_reset 03": 2, "slow_way_in 03x3; strobe_in_reset 03": 26,
         "slow_way_in 03x2; strobe_at_entry 03; strobe_in_reset 03": 4, "slow_way_in 03x3; strobe_at_entry 03; strobe_in_reset 03": 7}),
    # chip/tests/test_corners.py is about what the chip does with a host that is wrong, so ten of its tests leave the manual, each in the way that its name says
    "test_corners.test_a_section_for_a_place_that_does_not_exist": (
        "sections that never end, so that such an image does not start: 10 to 1F and 30 to 3F, and the same with the top two bits set. Twelve first bytes, each in three places and two images",
        {"nothing": 1, **{f"tag {where:02x}": 6 for where in (0x10, 0x11, 0x17, 0x1F, 0x30, 0x32, 0x3F, 0x50, 0x70, 0x90, 0xD0, 0xFF)}}),
    "test_corners.test_a_section_that_is_thrown_away_or_taken_for_the_settings": (
        "sections for memories that do not exist, which the chip throws away, and settings under another name, which it takes (I-121, I-137). 60 is the settings' own place "
        "with the top bits set, so the address 5 and the count 9 that the test gives it are named too. Under 21, 2F and E1 the watcher does not look at them, as the chip does not. "
        "The settings under another name are tried on both sides of the program, with one set of values in one image and with six in another (I-153, I-178, I-191, I-198, I-199)",
        {"nothing": 15, **{f"tag {where:02x}": 3 for where in (*range(0x03, 0x10), 0x43, 0xCF)}, **{f"tag {where:02x}": 14 for where in (0x21, 0x2F, 0xE1)}, "settings 05 09; tag 60": 14}),
    "test_corners.test_an_image_that_is_not_complete_does_not_start": (
        "some of the images that must not start have their program for group 3, 4 or 15, which do not exist: before the settings or after them, with one 02 or two, and each with settings that drive no pin and with settings that drive one", {"nothing": 42, "tag 03": 8, "tag 04": 8, "tag 0f": 8}),
    "test_corners.test_commands_that_do_not_exist_do_nothing": (
        "every command that the table does not have, once each in one run with a 10 while the chip runs, and a message for each group and place that does not exist, each in a run of its own. "
        "Then 73 to 77, the questions about groups that do not exist, while a record waits and in the middle of it (I-202)",
        {"nothing": 1, each("command_unknown", range(0x73, 0x78), 2): 1, each("command_unknown", set(range(256)) - TABLE) + "; image_in_run 10": 1, **{f"tag {where:02x}": 1 for where in [*range(0x03, 0x10), *range(0x20, 0x40)]}}),
    "test_corners.test_an_image_and_a_message_with_pauses_and_commands_in_between": (
        "every command that the table does not have, once in the middle of a section and once in the middle of a message, and there a 10 too",
        {each("command_unknown", set(range(256)) - TABLE, 2) + "; image_in_run 10": 1}),
    "test_corners.test_from_a_fast_host_to_a_slow_one": (
        "03 while the chip runs, which the manual forbids (I-076). The test shows what the chip does then", {"slow_way_in 03": 8}),
    "test_corners.test_start_without_begin": (
        "the codes of a slow host from a fast one, which are no commands: 90 in one run and 82 in another. Each of the six others is a run "
        "with that byte put right, or one that keeps the manual (I-152). And the run with 82 once more with 02 after it, which must start", {"nothing": 6, "command_unknown 90": 1, "command_unknown 82": 2}),
    "test_corners.test_the_answer_holds_still_until_the_next_question": (
        "what a slow host can send between two questions, after each of four questions, in one run without and one with data bytes that look like questions (I-210): every command that does not exist but F3 to F7, which are questions about groups "
        "that do not exist and change the answer (they have a test of their own), 03 and 10 while the chip runs, "
        "and a word for group 2, which has room the first time only. Not the stop: that is test_a_stop_leaves_the_answer_standing, which breaks no rule (I-143)",
        {"; ".join([each("command_unknown", SLOW_ODD, 4), "image_in_run 90x4", "no_room 02x3", "slow_way_in 83x4"]): 2}),
    "test_corners.test_a_question_about_a_group_that_does_not_exist_is_answered_with_00": (
        "F3 to F7 from a slow host, once each in one run, and after every question F8, which is no question and has to leave the answer alone (I-157)",
        {each("command_unknown", range(0xF3, 0xF8)) + " f8x10": 1}),
    "test_corners.test_all_64_instruction_codes": (
        "each instruction code with every other bit 0, which for one of them is a record of kind 0 that the assembler would not write", {"nothing": 64, "kind_zero 82": 1}),
}
COUNTED = ("clocks", "bytes", "records", "words", "shares", "reads", "asks")


def tests_of(module):
    """The names of the tests in chip/tests/MODULE.py"""
    def walk(suite):
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                yield from walk(item)
            else:
                yield item.id().split(".")[-1]
    return sorted(set(walk(unittest.defaultTestLoader.loadTestsFromName(f"chip.tests.{module}"))))


def differs(runs, expected):
    """What is wrong with the runs of one test, [what each run broke], against its entry in ON_PURPOSE, or with no entry: lines to print. None if nothing is"""
    seen, wanted = +Counter(runs), +Counter({"nothing": len(runs)} if expected is None else expected)        # + drops what is counted 0 times
    if seen == wanted:
        return None
    short = lambda text: text if len(text) < 150 else f"{text[:100]} ... {text[-40:]}"
    return [f"{seen[k]} runs and not {wanted[k]}: {short(k)}" for k in sorted(set(seen) | set(wanted), key=lambda k: (k == "nothing", k)) if seen[k] != wanted[k]]


def placed(test, runs):
    """Where and when the runs of one test broke a rule, as lines for chip/tests/rules_on_purpose.txt: how many runs the test has, and
    then each line of each report, with the number of its run. The runs are counted from 0 in the order in which the test made them"""
    return [f"{test} {len(runs)} runs"] + [f"{test} run {n}: {line}" for n, lines in enumerate(runs) for line in lines]


def runs_of(test, saved):
    """The other way round: the lines of each run of this test, from the lines of that file. None if the test is not in it"""
    mine = [line.split() for line in saved if line.split()[:1] == [test]]
    if not mine or mine[0][2:] != ["runs"]:
        return None
    runs = [[] for _ in range(int(mine[0][1]))]
    for _, _, number, *line in mine[1:]:
        runs[int(number.rstrip(":"))].append(" ".join(line))
    return runs


def misplaced(test, runs, saved):
    """What is wrong with where and when the runs of one test broke their rules, against the lines of chip/tests/rules_on_purpose.txt:
    lines to print. None if nothing is. `runs` is [(process, number of the run in that process, the lines of its report)]"""
    if len({process for process, _, _ in runs}) > 1:
        return ["its runs come from more than one process, so nobody knows their order"]
    seen, listed = placed(test, [lines for _, _, lines in sorted(runs)]), [line for line in saved if line.split()[:1] == [test]]
    if seen == listed:
        return None
    if not listed:
        return [f"{PLACED.name} does not have this test. It is written with --place"]
    changed = [line for line in difflib.unified_diff(listed, seen, lineterm="", n=0) if line[:1] in "+-" and line[:3] not in ("+++", "---")]
    return [f"not in the run or on the clock that {PLACED.name} has, in {len(changed)} lines. The first of them, - as listed and + as seen:", *changed[:6]]


def main():
    place = "--place" in sys.argv[1:]
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run([sys.executable, "-B", "-m", "unittest", *(f"chip.tests.{m}" for m in MODULES)], cwd=ROOT, env={**os.environ, "CHIP_RULES": folder}, capture_output=True, text=True)
        if done.returncode:
            print(done.stderr[-3000:])
            return 1
        return judge(folder, done.stderr.strip().splitlines()[-3], place)


def judge(folder, ran, place=False):
    """The reports in this folder, against what the tests may break. `ran` is unittest's line about how many tests ran. With `place` the
    file that says where and when is written from these reports, and not compared with them"""
    by_module, broke, watched, plain, reasons, kinds = defaultdict(Counter), defaultdict(Counter), defaultdict(set), Counter(), Counter(), defaultdict(list)
    lines_of, saved, fresh = defaultdict(list), PLACED.read_text().splitlines() if PLACED.exists() else [], []
    names = lambda suffix: {path.name[:-len(suffix)] for path in Path(folder).glob("*" + suffix)}
    asked, reports = names(".asked"), names(".txt")
    for name in sorted(asked ^ reports):
        print(f"{name}: {'the run was to be watched, and there is no report' if name in asked else 'a report that nobody asked for'}")
    if asked != reports:
        return 1
    for name in sorted(reports):
        test = name.rsplit(".", 2)[0]
        try:
            rules, last = cosim.parts(Path(folder, name + ".txt"))
        except ValueError:
            print(f"{name}: not a whole report")
            return 1
        seen = {word: int(number) for number, word in re.findall(r"(\d+) (\w+)", last)}
        module = test.split(".")[0]
        watched[module].add(test.split(".", 1)[1])
        by_module[module]["runs"] += 1
        for word in COUNTED:
            by_module[module][word] += seen[word]
        kinds[test].append(kind(rules))
        lines_of[test].append((int(name.rsplit(".", 2)[1]), int(name.rsplit(".", 2)[2]), rules))
        for line in rules:
            broke[test][line.split()[0]] += 1
    for name in names(".unwatched"):
        plain[name.split(".")[0]] += 1
        reasons[Path(folder, name + ".unwatched").read_text()] += 1
    print(f"{ran}, with the watcher next to the chip in every run of bench.sv, wild_tb.sv and loader_tb.sv on the chip's own Verilog with three groups. RTL.")
    print(f"{'':16}{'tests':>6}{'watched':>8}{'runs':>7}{'clocks':>11}{'bytes':>10}{'records':>9}{'words':>7}{'shared':>7}{'reads':>9}{'status':>8}{'runs not watched':>18}")
    total, rest = Counter(), {}
    for module in MODULES:
        c, every = by_module[module], tests_of(module)
        c.update(tests=len(every), watched=len(watched[module] & set(every)), plain=plain[module])
        rest[module] = sorted(set(every) - watched[module])
        total.update(c)
    for module, c in [*((m, by_module[m]) for m in MODULES), ("all", total)]:
        print(f"{module:16}{c['tests']:6}{c['watched']:8}{c['runs']:7}{c['clocks']:11}{c['bytes']:10}{c['records']:9}{c['words']:7}{c['shares']:7}{c['reads']:9}{c['asks']:8}{c['plain']:18}")
    for why, runs in sorted(reasons.items()):
        print(f"{runs} runs not watched: {why}")
    print("The numbers are of the watched runs. Tests without one use a chip that is not watched, or no simulation of the chip at all:")
    for module in MODULES:
        if rest[module]:
            print(f"   {module}: {', '.join(name[5:] for name in rest[module])}")
    bad = 0
    for test in sorted(set(broke) | set(ON_PURPOSE)):
        why, expected = ON_PURPOSE.get(test, ("", None))
        wrong = differs(kinds[test], expected)
        if wrong is None and place:
            fresh += placed(test, [lines for _, _, lines in sorted(lines_of[test])])
            wrong = misplaced(test, lines_of[test], fresh)                                  # only the question of the processes is left of it here
        elif wrong is None:
            wrong = misplaced(test, lines_of[test], saved)
        if wrong is None:
            dirty = sum(k != "nothing" for k in kinds[test])
            print(f"{test}: {dict(broke[test])} in {dirty} of {len(kinds[test])} runs, each as listed, in the run and on the clock that is listed. On purpose: {why}")
        else:
            bad += 1
            print(f"{test}: BROKE {dict(broke[test])}, {'and is not listed' if expected is None else 'which is not what is listed'}")
            for line in wrong:
                print(f"      {line}")
    print("no rule of the manual was broken in a watched run" if not broke else f"{len(set(broke) | set(ON_PURPOSE))} tests break a rule on purpose or did, {bad} of them not as listed")
    if place and not bad:
        head = ["# Where and when the tests of chip/tests/rules_all.py break a rule of the manual on purpose: every line of every run, as the watcher",
                "# wrote it (rule, clock, byte on ui), with the number of the run in its test. Written by python3 -B -m chip.tests.rules_all --place",
                "# and compared by every run without --place. Not to be edited by hand."]
        PLACED.write_text("\n".join(head + fresh) + "\n")
        print(f"{PLACED.name} written: {len(fresh) - len(ON_PURPOSE)} lines of {len(ON_PURPOSE)} tests")
    elif place:
        print(f"{PLACED.name} not written")
    return 1 if bad or not total["runs"] else 0


if __name__ == "__main__":
    sys.exit(main())
