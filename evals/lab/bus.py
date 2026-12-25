"""An independent I²C master and a small pin-driven reference peripheral.

This code has no dependency on the slot generator in sensor.py. The master
requests real ACKs, aborts on a NACK, and reconstructs words from sampled SDA.
"""
from .contract import Trace


class ReferenceSensor:
    def __init__(self, raw):
        self.registers = {6: 0x0054, 7: 0x0400, 5: 0xe000 | (raw % 8192)}
        self.reg = 5
        self.mode = "idle"
        self.nack = None
        self.prev = ("Z", "Z")
        self.sda = "Z"

    def change(self, scl, sda):
        old_clk, old_data = self.prev
        self.prev = scl, sda
        if old_clk == scl == "Z" and old_data != sda:
            self.mode = "address" if sda == "0" else "idle"
            self.bits = []
            self.sda = "Z"
        elif old_clk == "0" and scl == "Z" and self.mode in ("address", "pointer", "listen"):
            self.bits.append(int(sda == "Z"))
        elif old_clk == "Z" and scl == "0":
            self.fall()
        return self.sda

    def fall(self):
        if self.mode in ("address", "pointer") and len(self.bits) == 8:
            b = sum(v << (7-i) for i, v in enumerate(self.bits))
            stage = ("read" if b & 1 else "write") if self.mode == "address" else "pointer"
            match = self.mode == "pointer" or b >> 1 == 0x18
            if not match or self.nack == stage:
                self.nack, self.mode, self.sda = None, "idle", "Z"
                return
            if stage == "pointer":
                self.reg = b
            self.next_mode = {"write": "pointer", "pointer": "idle", "read": "send"}[stage]
            self.mode, self.sda = "ack", "0"
        elif self.mode == "ack":
            self.bits, self.mode, self.sda = [], self.next_mode, "Z"
            if self.mode == "send":
                self.tx = list(f"{self.registers[self.reg]:016b}")
                self.send()
        elif self.mode == "send":
            if len(self.tx) in (0, 8):
                self.mode, self.sda, self.bits = "listen", "Z", []
            else:
                self.send()
        elif self.mode == "listen":
            if self.bits == [0] and self.tx:
                self.mode = "send"
                self.send()
            else:
                self.mode = "idle"

    def send(self):
        self.sda = "Z" if self.tx.pop(0) == "1" else "0"


class Master:
    """CircuitPython bus subset at 100 or 400 kHz. Target response delay is one tick."""
    def __init__(self, target, period):
        self.target = target
        self.low, self.high = period * 8 // 15, period - period * 8 // 15
        self.locked = False
        self.reset_trace()

    def reset_trace(self):
        self.inputs = {"scl": [], "sda": []}
        self.trace = Trace(320, {"scl": [], "sda": []}, [])
        self.sda = "Z"

    def try_lock(self):
        if self.locked:
            return False
        self.locked = True
        return True

    def unlock(self):
        if not self.locked:
            raise RuntimeError("unbalanced unlock")
        self.locked = False

    def hold(self, clk, data, duration):
        t = self.trace.clocks
        for name, value in (("scl", clk), ("sda", data)):
            seq = self.inputs[name]
            if (seq[-1][1] if seq else "Z") != value:
                seq.append((t, value))
        self.sda = data
        old = self.target.sda
        new = self.target.change(clk, data)
        if new != old:
            self.trace.drives["sda"].append((t + 1, new))
        self.trace.clocks += duration
        return int(data == new == "Z")

    def slot(self, bit, delimiter=False):
        level = "Z" if bit else "0"
        self.hold("0", self.sda, 1)
        self.hold("0", level, self.low - 1)
        return self.hold("Z", level, (self.high + self.low)//2 if delimiter else self.high)

    def byte(self, value):
        for i in range(7, -1, -1):
            self.slot(value & (1 << i))
        if self.slot(1):
            raise OSError("I2C NACK")

    def transfer(self, address, payload, size):
        if not self.locked:
            raise RuntimeError("unlocked access")
        self.hold("Z", "0", self.high)
        result = bytearray()
        try:
            self.byte(address << 1)
            for v in payload:
                self.byte(v)
            if size:
                self.slot(1, True)
                self.hold("Z", "0", self.high)
                self.byte(address << 1 | 1)
                for i in range(size):
                    data = 0
                    for _ in range(8):
                        data = 2 * data + self.slot(1)
                    result.append(data)
                    self.slot(i == size - 1)
        finally:
            self.slot(0, True)
            self.hold("Z", "Z", 2 * (self.low + self.high))
        return result

    def writeto(self, address, payload):
        self.transfer(address, payload, 0)

    def writeto_then_readfrom(self, address, src, dst, *, out_start, out_end, in_start, in_end):
        dst[in_start:in_end] = self.transfer(address, src[out_start:out_end], in_end - in_start)
