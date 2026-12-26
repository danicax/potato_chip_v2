; Seven-byte RPM reply in data RAM. CRC-8/SAE-J1850, MSB first.
set A 255
octet: ld S B 0
xor A S
put B 0
set B 8
crc: shl A 1
if A & 256 reduce
goto step
reduce: xor A 285
step: sub B 1
if B != 0 crc
get B 0
add B 1
if B < 7 octet
xor A 255
st A 0 7
; SOF, then alternating passive/active pulses with data-dependent widths.
set A 599
drivet data 1 A
add A 200
set B 0
byte: ld S B 0
shl S 1
or S 1
pair: drivet data 0 A
add A 64
if S & 256 passive
goto second
passive: add A 64
second: drivet data 1 A
add A 64
if S & 128 next
add A 64
next: shl S 2
and S 511
if S != 256 pair
add B 1
if B < 8 byte
drivet data 0 A
