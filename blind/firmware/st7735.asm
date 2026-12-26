; Command / data in bit 8, eight data bits underneath. 12 clocks per bit.
sleep 32
drive cs 0
byte: ld S B 0
if S & 256 data
drive dc 0
goto setup
data: drive dc 1 @2
setup: set A 8
bit: if S & 128 one
drive mosi 0
goto pulse
one: drive mosi 1 @2
pulse: drive clk 1 @5
drive clk 0
shl S 1
sub A 1
if A != 0 bit
add B 1
if B < 14 byte
drive cs 1
