; Input RAM[3] = signal strength. Build header, checksum and parity here.
set A 1
st A 0 2
ld S 0 3
xor A S
st A 0 4
set B 2
frame: ld S B 0
mov A S
shr A 4
xor A S
mov S A
shr S 2
xor A S
mov S A
shr S 1
xor A S
xor A 1
and A 1
shl A 9
or A 3072
ld S B 0
shl S 1
or S A
st S B 0
add B 1
if B < 5 frame
; 16 ones, followed by three 11-bit characters. B tracks current polarity.
set S 511
st S 0 0
st S 0 1
set A 255
set B 0
word: get S 0
ld S S 0
bit: xor B 1
if B != 0 up
drivet data 0 A
goto half
up: drivet data 1 A
half: add A 32
if S & 1 mark
goto next
mark: xor B 1
if B != 0 high
drivet data 0 A
goto next
high: drivet data 1 A
next: add A 32
shr S 1
if S != 1 bit
get S 0
add S 1
put S 0
if S < 5 word
; Close the final stop bit with its boundary transition.
if B == 0 rise
drivet data 0 A
goto done
rise: drivet data 1 A
done: sleep 1
