; Reassemble little-endian magnitude and flags, with a 10 ms inter-bit timeout.
start: set S 0
set B 1
wait clk 0
wait clk 1
number: sample data
branch 0 skip
or S B
skip: shl B 1
when A
add A 2500
waitt clk 0 A timeout
waitt clk 1 A timeout
if B != 0 number
put S 0
set B 1
set S 0
flag: sample data
branch 0 next
or S B
next: shl B 1
if B == 256 report
when A
add A 2500
waitt clk 0 A timeout
waitt clk 1 A timeout
goto flag
report: get B 0
host byte B S
goto start
timeout: host timeout 1
goto start
