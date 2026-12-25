"""Byte responders for the S13 lane group. Only the low byte of PUT 7 is sent."""

NAMES = ("echo", "xor", "state", "register", "lookup")

# B starts at zero on the responder. Other lanes retain their index for PUT 6.
# Commit a register write after replying, before the next TAKE, so reads and
# writes both reply three turns after TAKE. The running sum can wrap at 16 bits.
_BODIES = {
    "echo": "put A 7",
    "xor": """xor A 0xa5
              put A 7""",
    "state": """add B A
                put B 7""",
    "register": """if A & 0x80 write
                   add A B
                   put A 7
                   goto receive
            write: and A 0x7f
                   put A 7
                   mov B A""",
    "lookup": """and A 0x0f
                 ld A A 0
                 put A 7""",
}


def program(name):
    """One assembly image for any of 1, 2 or 4 active lanes."""
    return f"""
                if B != 0 background
       receive: take A
                {_BODIES[name]}
                goto receive
    background: put B 6
                goto background
    """


def data(name):
    """Initial 16-bit SRAM words, indexed from data address zero."""
    if name not in NAMES:
        raise ValueError(name)
    return {j: (73 * j + 41) & 255 for j in range(16)} if name == "lookup" else {}


def expected(name, commands):
    """Reply bytes for one uninterrupted sequence, starting from reset."""
    table = data(name)
    replies = []
    stored = 0
    for x in commands:
        if name == "echo":
            y = x
        elif name == "xor":
            y = x ^ 0xa5
        elif name == "state":
            stored = (stored + x) & 255
            y = stored
        elif name == "register":
            if x & 0x80:
                stored = x & 0x7f
                y = stored
            else:
                y = stored + x
        else:
            y = table[x & 15]
        replies.append(y & 255)
    return replies
