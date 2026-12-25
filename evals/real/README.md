# Real protocols on the chip

Protocols that people use, each programmed and judged by somebody else (task T-035).

- **Codex Desktop** (Astra, OpenAI) reads the public standard and writes `PROTOCOL.txt`, a partner and a judge. Every judge first has to accept right waveforms that were written without the chip and refuse damaged ones.
- **Claude** (Anthropic) writes `solution.py` from `PROTOCOL.txt` alone, and tries it on the model with a partner of its own. The first version is committed before it meets the judge, and its result stays in this table.
- `python3 evals/real/play.py can --program` prints the program, plays every case on the model and says what the judge thinks. `--chip` adds the Verilog. The table comes from Codex Desktop's own runner, `review/real/score.py`.
- A protocol counts as solved when every case passes the judge on the model and the Verilog does the same on every clock.

Both know the chip well. So this shows what the chip can do, not how easy it is for a newcomer. That is what `evals/rehearsals` and `evals/unseen` are for.

| Protocol | The chip is | Lanes, instructions | First attempt | Commit of the attempt |
|---|---|---|---|---|
| WS2812B, one pixel | controller of the LED | 1, 30 | 9 of 9 | 37401f9 |
| SPI mode 0, reading a flash memory's identity | controller | 1, 18 | 8 of 8 | 37401f9 |
| I2C, reading a register with a repeated START and held clocks | controller | 1, 91 | 6 of 6 | 37401f9 |
| 1-Wire, reading a device's number and its check | controller | 1, 49 | 5 of 5 | 37401f9 |
| PS/2, one key | keyboard | 1, 22 | 7 of 7 | d87a375 |
| CAN, a frame with one byte, CRC and stuff bits | sender | 1, 71 | 10 of 10 | d87a375 |
| SWD, reading a target's identification | debugger | 1, 50 | 7 of 7 | d87a375 |
| DMX512, one packet with up to 512 slots | sender | 1, 42 | 5 of 5 | 8fcbdf8 |
| DALI, one command in Manchester code | controller | 1, 31 | 5 of 5 | 8fcbdf8 |
| NEC infrared, with its 38 kHz carrier | remote control | 1, 57 | 5 of 5 | 8fcbdf8 |

Together: **67 of 67 cases** in 17,214,436 clocks, on the model and on the Verilog. The judges refused 660 damaged waveforms and ten that look right but carry a wrong message. `python3 -B review/real/audit.py --history` checks
the saved results and that they belong to these commits. Codex Desktop also replayed all 67 on the gates of layout S10D, without wire delays (M-0258). How it was judged: `review/real/README.md` in the project.

**What the cases leave out.** Claude damaged its own programs line by line to see what the judges let through. Most survivors only wait longer, which the descriptions allow. Two were real mistakes:

- A CAN program that mixes up its history after a stuff bit passed all ten cases, though it sends a wrong frame for five of the 64 possible values.
- An I2C program that does not wait for a held clock in the second byte passed all six, because no case holds the clock there.

So `python3 evals/real/play.py ws2812 can i2c --every --chip` adds all 64 values for WS2812 and CAN, and a clock that is held at each of the 38 pulses of I2C. Our programs get all 173 right on the model and on the Verilog. Two situations that the descriptions leave out have tests in
`evals/tests/test_play.py`: a CAN frame that nobody acknowledges, and a host that forbids the PS/2 keyboard to send a second time. This came
after the first attempts, and the programs were not changed.

Some judges were committed a few minutes after the programs that they judge. Codex Desktop wrote them without opening the programs, and Claude had not seen them. The order of the commits alone does not prove that.

Levels: model and RTL at 48 MHz, with ideal digital wires. No pads, no analog levels, no real device.
