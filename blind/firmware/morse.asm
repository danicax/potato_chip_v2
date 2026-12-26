; Read four decimal digits. A table in RAM at 4 maps each to five elements
; with a sentinel. The timer counts in milliseconds at this 1 kHz test clock.
set A 199
digit: ld S B 0
ld S S 4
element: drivet data 1 A
add A 100
if S & 1 dash
goto finish
dash: add A 200
finish: drivet data 0 A
add A 100
shr S 1
if S != 1 element
add A 200
add B 1
if B < 4 digit
