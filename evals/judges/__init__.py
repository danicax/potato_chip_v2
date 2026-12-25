"""Only a named pin-rule violation is a design result. Other errors are fatal."""


class Violation(Exception):
    def __init__(self, rule, detail):
        self.rule = rule
        super().__init__(f"{rule}: {detail}")


def require(condition, rule, detail):
    if not condition:
        raise Violation(rule, detail)


def edges(levels, before, after):
    return [t for t in range(1, len(levels))
            if levels[t-1] == before and levels[t] == after]


def byte(bits):
    return int("".join(bits), 2)
