"""Run on a Raspberry Pi Pico running MicroPython after loading the ULX3S."""
from machine import Pin, SPI
from time import sleep_us, ticks_ms, ticks_diff
import rp2
from bench_data import trials
from decode import unpack


@rp2.asm_pio(out_init=rp2.PIO.OUT_LOW, sideset_init=(rp2.PIO.OUT_HIGH, rp2.PIO.OUT_LOW),
             out_shiftdir=rp2.PIO.SHIFT_RIGHT, in_shiftdir=rp2.PIO.SHIFT_LEFT)
def exchange():
    # Side-set bit 0 is clock, bit 1 is active-high select. Read both
    # the reply and a separate copy of its driver enable on every edge.
    wrap_target()
    pull(block).side(1)
    mov(isr, null).side(1)
    set(x, 6).side(1)
    set(y, 7).side(1)
    label("command")
    out(pins, 1).side(3) [3]
    in_(pins, 2).side(2) [2]
    jmp(x_dec, "command").side(2)
    label("response")
    nop().side(3) [3]
    in_(pins, 2).side(2) [2]
    jmp(y_dec, "response").side(2)
    nop().side(3) [3]
    nop().side(1) [7]
    in_(pins, 2).side(1)
    push(block).side(1)
    wrap()


def main():
    reset = Pin(6, Pin.OUT, value=0)
    cs = Pin(5, Pin.OUT, value=1)
    spi = SPI(0, baudrate=500000, polarity=0, phase=0, bits=8,
              sck=Pin(2), mosi=Pin(3), miso=Pin(4))
    Pin(10, Pin.IN, Pin.PULL_DOWN)
    Pin(11, Pin.IN, Pin.PULL_DOWN)
    sm = rp2.StateMachine(0, exchange, freq=8000000, out_base=Pin(7),
                          sideset_base=Pin(8), in_base=Pin(10))

    def host(value):
        rx = bytearray(1)
        tx = bytes([value])
        cs(0)
        sleep_us(2)
        spi.write_readinto(tx, rx)
        sleep_us(2)
        cs(1)
        sleep_us(2)
        return rx[0]

    def status():
        host(0xf7)
        if host(0xf7) != 3:
            raise ValueError("Check the host wires and V2 status")

    try:
        sm.active(1)
        sleep_us(100)
        reset(1)
        sleep_us(100)
        for name, image, vectors in trials:
            for byte in image:
                host(byte)
            status()
            for request, expected in vectors:
                sm.put(request)
                start = ticks_ms()
                while not sm.rx_fifo():
                    if ticks_diff(ticks_ms(), start) > 100:
                        raise ValueError("PIO timeout")
                got = unpack(sm.get())
                if got != expected:
                    raise ValueError("%s wire order %02x got %02x expected %02x" %
                                     (name, request, got, expected))
                status()
            print("PASS", name, len(vectors))
    finally:
        reset(0)
        sm.active(0)
        cs(1)


if __name__ == "__main__":
    main()
