"""I2C: a port expander, a clock chip and a game controller. p0 SCL, p1 SDA. The chip reads along: start, stop, and nine bits at a time, of which the last is the confirmation."""
from evals.field.heard import Piece

STACK = [("i2c", {"scl": 0, "sda": 1}, {})]
PIECES = [Piece("port expander PCA9571", "i2c/nxp_pca9571/pca9571_sequence.sr", {"p0": 1, "p1": 0}, 0, 5),
          Piece("clock DS3231", "i2c/rtc_dallas_ds3231/ds3231_ex1.sr", {"p0": 0, "p1": 1}, 0, 2.5),
          Piece("potentiometer AD5258", "i2c/potentiometer/analog_devices_ad5258/ad5258_read_32_write_255_read_255.sr", {"p0": 0, "p1": 1}, 0, 2.8)]


def said(lines, piece):
    out = []
    for kind, text in lines:
        if kind in ("start", "repeat-start", "stop"):
            out.append("stop" if kind == "stop" else "start")
        elif ": " in text:
            value = int(text.split(": ")[1], 16)
            out.append([value << 1 | (kind == "address-read") if kind.startswith("address") else value])
        elif kind in ("ack", "nack"):
            out[-1].append(int(kind == "nack"))
        elif kind == "warning":
            out.append(text)
    return out[:-1] if isinstance(out[-1], list) and len(out[-1]) == 1 else out        # the piece ended before the confirmation


def told(records, piece):
    return [kind if kind in ("start", "stop") else [value >> 1 & 255, value & 1] for kind, value in records]


def program(piece):
    return [("""
        wait p0 1
        wait p1 1
idle:   sample p1               ; both are high. SDA falls first: a start
        branch 1 idle
        sample p0
        branch 0 lost
start:  host start
        set S 1
bit:    wait p0 0
        wait p0 1
        in p1
        branch 1 one
zero:   sample p0               ; as long as SCL is high, SDA must not change
        branch 0 done
        sample p1
        branch 0 zero
        sample p0
        branch 0 done
        host stop
        goto idle
one:    sample p0
        branch 0 done
        sample p1
        branch 1 one
        sample p0
        branch 0 done
        goto start
done:   if S & 512 full
        goto bit
full:   host byte S
        set S 1
        goto bit
lost:   wait p0 1
        wait p1 1
        goto idle
""", 1)]
