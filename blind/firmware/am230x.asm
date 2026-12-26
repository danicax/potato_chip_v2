; Sensor. Prepare the checksum once. The wire is either released or low.
set A 0
loop 3 4
ld S B 0
add A S
add B 1
and A 255
st A 0 4
idle: wait sda 0
when B
wait sda 1
when A
mov S A
sub S B
if S < 1000 idle
host start S
add A 27
drivet sda 0 A
add A 80
drivet sda Z A
add A 80
set B 0
byte: ld S B 0
shl S 1
or S 1
bit: drivet sda 0 A
add A 50
drivet sda Z A
add A 26
if S & 256 long
goto next
long: add A 44
next: shl S 1
and S 511
if S != 256 bit
add B 1
if B < 5 byte
drivet sda 0 A
add A 50
drivet sda Z A
