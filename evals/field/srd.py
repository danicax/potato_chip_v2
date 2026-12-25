"""Runs the protocol decoders of the sigrok project in plain Python.

    python3 evals/field/srd.py                    # repeat sigrok's own tests and compare with the results it publishes
    python3 evals/field/srd.py uart can           # only for these decoders

sigrok is a free logic analyser project (sigrok.org). Its decoders are Python files that normally run inside a C library.
The rules of that library which they rely on are written down here again, after reading its source: above all `wait`.

The decoders are not ours (GPL) and are not in this repository. `decoders.sha256` lists the files that Claude has read
from beginning to end. Only those run, and what runs is exactly the text that was checked.
"""
import configparser
import hashlib
import re
import sys
import types
import zipfile
from bisect import bisect_right
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIGROK = HERE.parents[1] / ".tools/sigrok"
READ = dict(reversed(line.split()) for line in (HERE / "decoders.sha256").read_text().splitlines() if line and line[0] != "#")
ANN, PYTHON, BINARY, META = range(4)
KINDS = {"annotation": ANN, "python": PYTHON, "binary": BINARY}


class End(BaseException):
    """No more samples. The library ends `decode` from inside `wait` in the same way."""


class Decoder:
    """What a sigrok decoder inherits"""
    channels = optional_channels = options = annotations = binary = ()
    samplenum = 0
    matched = None

    def register(self, kind, proto_id=None, meta=None):
        return kind

    def has_channel(self, index):
        return self._used[index]

    def put(self, start, end, kind, data):
        self._run.out.append((self.id, kind, start, end, data))
        if kind == PYTHON:
            for upper in self._above:
                upper.decode(start, end, data)

    def wait(self, conditions=None):
        """The next sample at which one of the conditions holds, beginning with the sample of the last answer.
        A condition is a dict: channel -> h(igh), l(ow), r(ise), f(all), e(dge), or "skip" -> number of samples."""
        run, now = self._run, self._now
        if not conditions:
            conditions = [{"skip": 1 if now or self._waited else 0}]
        elif isinstance(conditions, dict):
            conditions = [conditions]
        self._waited = True
        wanted = [now + c["skip"] if "skip" in c else None for c in conditions]
        assert all(len(c) == 1 for c in conditions if "skip" in c), "skip together with a pin"
        at, k = now, bisect_right(self._times, now) - 1
        while at < run.length:
            levels = self._levels[k]
            before = self._before if at == now else self._levels[k - 1] if self._times[k] == at else levels
            found = tuple(at == w if w is not None else all(self._holds(what, before[pin], levels[pin]) for pin, what in c.items())
                          for c, w in zip(conditions, wanted))
            if any(found):
                self.samplenum = self._now = at
                self.matched, self._before = found, levels
                return levels
            ahead = [w for w in wanted if w is not None and w > at]
            if k + 1 < len(self._times):
                ahead.append(self._times[k + 1])
            if not ahead:
                break
            at = min(ahead)
            if k + 1 < len(self._times) and self._times[k + 1] == at:
                k += 1
        raise End

    @staticmethod
    def _holds(what, before, level):
        if what == "e":
            return before != level
        return level == (what in "hr") and (what in "hl" or before != level)


def _module(name, text, path, package):
    module = types.ModuleType(name)
    module.__package__ = package
    sys.modules[name] = module
    exec(compile(text, str(path), "exec"), module.__dict__)
    return module


def _text(name):
    """The text of a decoder file, if it is the one that was read"""
    path = SIGROK / "decoders" / name
    content = path.read_bytes()
    if READ.get(name) != hashlib.sha256(content).hexdigest():
        raise PermissionError(f"{name} is not in decoders.sha256: read it first")
    return content.decode(), path


_loaded = {}


def load(name):
    if not _loaded:
        shim = types.ModuleType("sigrokdecode")
        shim.Decoder, shim.SRD_CONF_SAMPLERATE = Decoder, "samplerate"
        shim.OUTPUT_ANN, shim.OUTPUT_PYTHON, shim.OUTPUT_BINARY, shim.OUTPUT_META = ANN, PYTHON, BINARY, META
        sys.modules["sigrokdecode"] = shim
        sys.modules["common"] = types.ModuleType("common")
        sys.modules["common.srdhelper"] = types.ModuleType("common.srdhelper")
        _module("common.srdhelper.mod", *_text("common/srdhelper/mod.py"), "common.srdhelper")
        _module("common.srdhelper", *_text("common/srdhelper/__init__.py"), "common.srdhelper")
        _loaded[""] = None
    if name not in _loaded:
        package = f"sigrok_{name}"
        sys.modules[package] = types.ModuleType(package)
        for part in sorted((n[:-3].split("/")[1] for n in READ if n.startswith(name + "/") and "__" not in n), key=lambda p: p == "pd"):
            _module(f"{package}.{part}", *_text(f"{name}/{part}.py"), package)
        _loaded[name] = sys.modules[f"{package}.pd"].Decoder
    return _loaded[name]


class Recording:
    """Signals as lists of the samples at which they change. `signals[n]` is (first level, [samples])."""
    def __init__(self, signals, rate, length):
        self.signals, self.rate, self.length = signals, rate, length

    @classmethod
    def read(cls, path, channels):
        """The given channels of a sigrok session file: a zip with an ini file and raw samples"""
        with zipfile.ZipFile(path) as z:
            ini = configparser.ConfigParser()
            ini.read_string(z.read("metadata").decode())
            device = ini["device 1"]
            name, unit = device["capturefile"], int(device["unitsize"])
            parts = [n for n in z.namelist() if re.fullmatch(re.escape(name) + r"(-\d+)?", n)]
            data = b"".join(z.read(n) for n in sorted(parts, key=lambda n: int(n[len(name) + 1:] or 0)))
        rate = 0                                                # what the library says if the file does not
        if "samplerate" in device:
            number, what = re.fullmatch(r"([\d.]+) *([kMG]?)(?:Hz)?", device["samplerate"]).groups()
            rate = round(float(number) * {"": 1, "k": 1e3, "M": 1e6, "G": 1e9}[what])
        signals = {}
        for c in channels:
            plane = data[c // 8::unit].translate(bytes(b >> c % 8 & 1 for b in range(256)))
            level, changes, at = plane[0], [], 0
            while (at := plane.find(1 - (level + len(changes)) % 2, at)) >= 0:
                changes.append(at)
            signals[c] = plane[0], changes
        return cls(signals, rate, len(data) // unit)


    @classmethod
    def of(cls, rows, rate, every=1):
        """From the levels of all pins on each clock. `every` 48 is a logic analyser that looks on every 48th clock."""
        rows = rows[::every]
        before, signals = rows[0], {n: (level, []) for n, level in enumerate(rows[0])}
        for at, row in enumerate(rows):
            if row != before:
                for n, level in enumerate(row):
                    if level != before[n]:
                        signals[n][1].append(at)
                before = row
        return cls(signals, rate / every, len(rows))


class Run:
    """`stack` is a list of (decoder, {its channel: number of the signal}, {option: value}), from the pins upwards."""
    def __init__(self, recording, stack, initial=None):
        self.out, self.length, self.error = [], recording.length, None
        decoders = []
        for name, channels, options in stack:
            d = load(name)()
            names = [c["id"] for c in (*d.channels, *d.optional_channels)]
            assert set(channels) <= set(names), (name, channels)
            d.options = {o["id"]: o["default"] for o in d.options}
            for key, value in options.items():
                d.options[key] = type(d.options[key])(value)
            d._run, d._above, d._now, d._waited = self, [], 0, False
            d._used = [n in channels for n in names]
            self._levels(d, [recording.signals[channels[n]] if n in channels else None for n in names])
            d._before = tuple((initial or {}).get(n, level) for n, level in zip(names, d._levels[0]))
            decoders.append(d)
        for lower, upper in zip(decoders, decoders[1:]):
            lower._above.append(upper)
        try:
            for d in decoders:
                if hasattr(d, "metadata"):
                    d.metadata("samplerate", recording.rate)
            for d in reversed(decoders):
                d.start()
            decoders[0].decode()
        except End:
            pass
        except Exception as e:                                  # some of sigrok's tests expect one
            self.error = e

    @staticmethod
    def _levels(d, signals):
        times = sorted({0}.union(*(s[1] for s in signals if s)))
        columns = []
        for s in signals:
            if s is None:
                columns.append([255] * len(times))              # what the library shows for a channel that is not connected
                continue
            level, changes, column = s[0], set(s[1]), []
            for t in times:
                level ^= t in changes
                column.append(level)
            columns.append(column)
        d._times, d._levels = times, list(zip(*columns)) if columns else [()] * len(times)

    def text(self, name, kind, only=None):
        """In the form of sigrok's published results"""
        cls, lines = load(name), []
        for who, k, start, end, data in self.out:
            if who != name or k != KINDS[kind]:
                continue
            if kind == "python":
                lines.append(f"{start}-{end} {name}: {data!r}\n")
                continue
            names = cls.annotations if kind == "annotation" else cls.binary
            if only and names[data[0]][0] != only:
                continue
            lines.append(f"{start}-{end} {name}: {names[data[0]][0]}:" + "".join(f' "{t}"' for t in data[1]) + "\n" if kind == "annotation"
                         else f"{start}-{end} {name}:" + "".join(f" {b:02x}" for b in data[1]) + "\n")
        return "".join(lines)

    def annotations(self, name, *classes):
        """[(class, longest text)]"""
        names = [a[0] for a in load(name).annotations]
        return [(names[d[0]], d[1][0]) for who, k, _, _, d in self.out if who == name and k == ANN and (not classes or names[d[0]] in classes)]


def tests(name):
    """sigrok's own tests of a decoder: (name, stack, initial pins, recording, [(decoder, kind, class, file)])"""
    test = None
    folder = SIGROK / "test/decoder/test" / name
    for line in (folder / "test.conf").read_text().splitlines():
        w = line.split("#")[0].split()
        if not w:
            continue
        if w[0] == "test":
            if test:
                yield test
            test = [w[1], [], {}, None, []]
        elif w[0] == "protocol-decoder":
            settings = {"channel": {}, "option": {}, "initial_pin": {}}
            for kind, pair in zip(w[2::2], w[3::2]):
                key, value = pair.split("=")
                settings[kind][key] = value if kind == "option" else int(value)
            test[1].append((w[1], settings["channel"], settings["option"]))
            test[2].update(settings["initial_pin"])
        elif w[0] == "stack":
            assert w[1:] == [s[0] for s in test[1]], line
        elif w[0] == "input":
            assert len(w) == 2, line
            test[3] = SIGROK / "dumps" / w[1]
        elif w[0] == "output":
            only = w[w.index("class") + 1] if "class" in w else None
            test[4].append((w[1], w[2], only, w[-1] if w[2] == "exception" else folder / w[-1]))
        else:
            raise ValueError(line)
    yield test


def repeat(name):
    """Runs sigrok's tests of one decoder. Returns (results that agree, [what differs])"""
    good, bad = 0, []
    for test, stack, initial, path, outputs in tests(name):
        run = Run(Recording.read(path, {n for s in stack for n in s[1].values()}), stack, initial)
        for who, kind, only, expected in outputs:
            if kind == "exception":
                same = type(run.error).__name__ == expected
            else:
                same = run.error is None and run.text(who, kind, only) == expected.read_text()
            good += same
            if not same:
                bad.append(f"{name} {test}: {who} {kind} {only or ''} {run.error or ''}")
    return good, bad


def main(names):
    total, wrong = 0, []
    for name in names or sorted({n.split("/")[0] for n in READ} - {"common"}):
        good, bad = repeat(name)
        print(f"{name:16} {good:4} of {good + len(bad):4} published results repeated")
        total, wrong = total + good, wrong + bad
    print(*wrong, f"{total} of {total + len(wrong)} results agree with sigrok's", sep="\n")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
