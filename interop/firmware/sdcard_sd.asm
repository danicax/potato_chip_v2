; Native SD command wire. One word per 16 bits, sampled on CLK rising.
; Reject unsupported headers only after consuming the whole token.
idle: wait clk 0
wait clk 1
sample cmd
branch 1 idle
set S 0
set B 15
set A 0
put A 0
bit: now A
add A 1200
waitt clk 0 A timeout
waitt clk 1 A timeout
in cmd
sub B 1
if B != 0 bit
get A 0
st S A 0
add A 1
put A 0
set B 16
if A < 3 bit
ld A 0 0
set B 0x4800
if A != B reject
ld A 0 1
if A != 1 reject
mov B S
shr B 8
; CRC7 remainder after 48 00 00 01 is 0x58. Fold in the live byte.
set S 88
set A 8
crc: shl S 1
if B & 128 flip
goto reduce
flip: xor S 128
reduce: if S < 128 next
xor S 137
next: shl B 1
sub A 1
if A != 0 crc
shl S 1
or S 1
ld B 0 2
mov A B
and A 255
if A != S reject
; Changing the transmission bit changes the CRC/end octet by 0x94.
xor B 148
st B 0 2
set A 2048
st A 0 0
shr B 8
host byte B
set S 3
gap: now A
add A 1200
waitt clk 0 A timeout
waitt clk 1 A timeout
sub S 1
if S != 0 gap
put S 0
word: get B 0
ld S B 0
add B 1
put B 0
set A 32768
send: now B
add B 1200
waitt clk 0 B timeout
if S & A high
drive cmd 0
goto hold
high: drive cmd 1
hold: waitt clk 1 B timeout
shr A 1
if A != 0 send
get B 0
if B < 3 word
now B
add B 1200
waitt clk 0 B timeout
drive cmd Z
goto idle
reject: host error 1
goto idle
timeout: drive cmd Z
host timeout 1
goto idle
