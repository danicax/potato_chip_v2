; RC6 mode 0, active high envelope. One half-bit is 444 us.
set A 999
drivet ir 1 A
add A 2664
drivet ir 0 A
add A 888
; Start 1 followed by mode 000.
drivet ir 1 A
add A 444
drivet ir 0 A
add A 444
loop 4 3
drivet ir 0 A
add A 444
drivet ir 1 A
add A 444
ld B 0 0
if B == 0 clear
drivet ir 1 A
add A 888
drivet ir 0 A
goto payload
clear: drivet ir 0 A
add A 888
drivet ir 1 A
payload: add A 888
ld S 0 1
set B 32768
bit: if S & B one
drivet ir 0 A
add A 444
drivet ir 1 A
goto next
one: drivet ir 1 A
add A 444
drivet ir 0 A
next: add A 444
shr B 1
if B != 0 bit
drivet ir 0 A
