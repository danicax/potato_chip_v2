"""WS281x: the data for a string of coloured lights. p0. 800,000 bits a second. Short is 0, long is 1. Recorded with only four to six samples per bit."""
from evals.field.heard import Piece

STACK = [("rgb_led_ws281x", {"din": 0}, {})]
PIECES = [Piece("a string, 5 samples per us", "led/ws281x/ws281x_4ch_5mhz_snippet.sr", {"p0": 0}, 0.9, 8.5),
          Piece("a ring of 24", "led/ws2812b_neopixel24/ws2812b_neopixel24_4mhz_snippet.sr", {"p0": 0}, 0, 10)]


def said(lines, piece):
    return [int(text[1:], 16) for kind, text in lines if kind == "rgb"]


def told(records, piece):
    values = [v & 255 for _, v in records]                  # green comes first
    return [r << 16 | g << 8 | b for g, r, b in zip(values[::3], values[1::3], values[2::3])]


def program(piece):
    return [("""
        wait p0 0
byte:   loop 4 8
        wait p0 1
        sleep 30                ; looks 0.65 us after the rise: in these recordings a 0 is up to 0.6 long, and a 1 at least 0.75
        in p0
        wait p0 0
        host byte S
        goto byte
""", 1)]
