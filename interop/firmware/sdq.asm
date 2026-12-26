; 10 MHz. 100 clocks per cell. A break discards a partial byte.
start: set B 1
set S 0
bit: wait sdq 0
when A
wait sdq 1
put B 0
when B
sub B A
if B >= 121 reset
if B >= 51 zero
get B 0
or S B
goto advance
zero: get B 0
advance: shl B 1
if B != 256 bit
host byte S
goto start
reset: host start 0
goto start
