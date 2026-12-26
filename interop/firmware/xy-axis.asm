; Replace AXIS with the pin and INDEX and PAR with private scratch indices.
set A 191
frame: drivet AXIS 0 A
get B INDEX
ld S B 0
mov B S
shr B 8
xor B S
mov S B
shr B 4
xor S B
mov B S
shr B 2
xor B S
mov S B
shr S 1
xor S B
xor S 1
and S 1
put S PAR
add A 48
drivet AXIS 1 A
get B INDEX
ld S B 0
add B 1
put B INDEX
set B 32768
bit: add A 24
if S & B high
drivet AXIS 0 A
goto advance
high: drivet AXIS 1 A
advance: shr B 1
if B != 0 bit
get S PAR
add A 24
if S == 1 one
drivet AXIS 0 A
goto next
one: drivet AXIS 1 A
next: add A 24
get B INDEX
if B < 4 frame
drivet AXIS 0 A
