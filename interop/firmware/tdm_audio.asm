; Four 16-bit slots MSB first. Stage all words before emitting host records.
; A new sync on a sampling edge discards a partial frame.
sync: wait frame 1
wait clock 1
restart: wait clock 0
set B 0
slot: set A 16
bit: wait clock 1
sample frame
branch 1 restart
in data
wait clock 0
sub A 1
if A != 0 bit
st S B 0
add B 1
if B < 4 slot
set B 0
report: ld S B 0
host byte B S
add B 1
if B < 4 report
goto sync
