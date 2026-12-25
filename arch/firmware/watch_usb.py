"""One continuous SE0 hold cancels either crossover wait or error recovery."""

from arch.firmware.usb_early import DECODER


def watch(cpb):
    setup = f"""
        wset 0 dp dm 0 0 hold eop
        warm 0 {cpb * 63 // 200 + 1}
"""
    # After a stuffing error the context runs off the end. Only EOP wakes it.
    finish = """
eop:    wait dm 1
        host eop
        wack 1
        goto idle
error:  host error
"""
    return [setup + DECODER.format(bit=cpb, guard=cpb * 3 // 20, fall="wait dm 1", cross="rise") + finish]
