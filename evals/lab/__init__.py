"""Reproducible peripheral laboratory workloads, independent of the chip firmware."""
from .sensor import sensor_cases, injection_cases
from .traffic import bridge_cases, concurrent_cases, recovery_cases, serial_cases
from .stress import deadlines, full_board, rom_faults


def cases():
    for group in (sensor_cases, injection_cases, recovery_cases, concurrent_cases,
                  deadlines, full_board, rom_faults, bridge_cases, serial_cases):
        yield from group()
