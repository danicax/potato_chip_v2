; 64 x 16 volatile memory. Shared word 0 is the write-enable latch.
; Poll select as well as SK so a stopped clock cannot block deselection.
idle: drive so Z
wait cs 1
start: call rising 00000000
sample si
branch 1 command
call falling 00000000
goto start
command: set S 0
set B 8
header: call falling 00000000
call rising 00000000
in si
sub B 1
if B != 0 header
mov A S
and A 63
if S & 128 read
if S & 64 write
and S 48
if S == 48 enable
if S != 0 finish
put S 0
goto finish
enable: set S 1
put S 0
goto finish
read: if S & 64 finish
drive so 0
ld S A 0
host byte A S
set B 32768
send: call falling 00000000
call rising 00000000
if S & B one
drive so 0
goto step
one: drive so 1
step: shr B 1
if B != 0 send
goto finish
write: set B 16
receive: call falling 00000000
call rising 00000000
in si
sub B 1
if B != 0 receive
wait cs 0
get B 0
if B == 0 locked
st S A 0
host stop A S
goto idle
locked: host error A
goto idle
finish: wait cs 0
goto idle
rising: sample cs
branch 0 cancelled
sample sk
branch 0 rising
ret 1
falling: sample cs
branch 0 cancelled
sample sk
branch 1 falling
ret 0
cancelled: ret 1
goto idle
