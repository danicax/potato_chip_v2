; Modified Miller. Falling marks are 8 clocks of a 32-clock cell.
; S holds a byte LSB first with an end marker. B remembers the last bit.
set A 63
word: get B 1
ld S B 0
add B 1
put B 1
get B 0
bit: if S & 1 mark
if B != 0 silent
drivet data 0 A
add A 8
drivet data 1 A
add A 24
goto space
silent: add A 32
space: set B 0
goto next
mark: add A 16
drivet data 0 A
add A 8
drivet data 1 A
add A 8
set B 1
next: shr S 1
if S != 1 bit
put B 0
get B 1
if B < 6 word
