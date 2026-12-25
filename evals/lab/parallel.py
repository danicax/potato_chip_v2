"""S13 with the peripheral suite plus independent and bridged serial traffic."""
from arch.firmware import parallel_io, tracking
from . import applications
from .s13 import capture


def program(profile):
    if profile == "i2c+spi+uart":
        return parallel_io.board()
    if profile == "uart-spi":
        return parallel_io.bridge()
    if profile == "uart-rx":
        return tracking.program()
    return applications.program(profile)
