; Bit 7 selects a counter update. Other commands return a transformed byte.
rxif A 128 update
xor A 0x33
tx.add A 5
update:
and A 0x7f
add B A
tx.xor B 0
