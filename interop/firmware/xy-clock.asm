; Two lanes share this program. One makes CLK, one marks parity with SYNC low.
set A 191
if B != 0 sync
loop 4 80
drivet clk 1 A
add A 12
drivet clk 0 A
add A 12
drivet clk 1 A
goto done
sync: loop 4 4
drivet sync 1 A
add A 456
drivet sync 0 A
add A 24
drivet sync 1 A
done: sleep 1
