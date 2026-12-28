; Synthetic speaker (docs/LEARN.md, learner development): asynchronous
; serial 8N1 as fast as a software loop sends it: four slots (eight
; cycles) a bit, 7.5 Mbit/s at 60 MHz. Four characters a message; the time
; to fetch the next character lengthens the stop bit.
.equ TX, uo3
        ldi   r1, 8
        set   TX                ; idle high
loop:   pop   r0
        ldih  r0, 0xFF          ; ones above the data: stop bit and idle
        shl   r0                ; bit 0 = start bit
        ldi   r2, 10
        sett  r1
        waitd 1
        rcr   r0
bit:    wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, bit
        bra   loop
