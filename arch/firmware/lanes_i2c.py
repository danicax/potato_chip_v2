"""I2C target for the lane candidates of tasks/T-005.md: the faster plain program, with its two flag words moved from data memory to shared registers 0 and 1.

Found by Codex Desktop (M-0065). `get` takes one clock where `ld` takes two, and lanes never wait for each other.
"""

import re


def lanes(early):
    return [re.sub(r"\bst (\w) 0 ([01])\b", r"put \1 \2", re.sub(r"\bld (\w) 0 ([01])\b", r"get \1 \2", text)) for text in early]
