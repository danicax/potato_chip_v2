; Four staged register writes, one simultaneous latch, then an immediate write.
set B 0
sleep 64
write: ld S B 0
set A 11
bit: if S & 1024 one
drive data 0 @9
goto pulse
one: drive data 1 @10
pulse: drive clk 0 @24
drive clk 1 @10
shl S 1
sub A 1
if A != 0 bit
sleep 32
drive load 0 @32
drive load 1 @32
add B 1
if B < 4 write
if B == 5 done
drive ldac 0 @32
goto write
done: sleep 1
