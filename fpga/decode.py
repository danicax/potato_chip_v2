def unpack(word):
    # Seven undriven pairs, eight driven pairs, one released pair.
    if (word & 0xaaaaaaaa) != 0x0002aaa8:
        raise ValueError("Unexpected output enable at Pico pins: %08x" % word)
    return sum(((word >> (16-2*i)) & 1) << i for i in range(8))
