; Synthetic speaker: a length that carries a 16-bit number. The line idles
; high (open drain). A message is a low pulse of 20 us for every unit of
; a 12-bit number (low byte first in the inbox, then the high four bits),
; at least 1, then high for 2 ms, then a second low pulse of 10 us for
; every unit of a third byte counted down from 300 (300 - byte units),
; then high for at least 5 ms.
.equ LINE, uio2
.equ TICK, 20                   ; 10 us at 2 MHz
        od    LINE
        ldi   r1, TICK
loop:   pop   r0                ; low byte
        pop   r3                ; high bits
        pop   r4
        swap  r3
        or    r0, r3
        ldw   r5, 300
        sub   r5, r4
        sett  r1
        clr   LINE
w1:     waitd 2
        djnz  r0, w1
        set   LINE
        waitd 200
        clr   LINE
w2:     waitd 1
        djnz  r5, w2
        set   LINE
        ldi   r2, 2
quiet:  waitd 250
        djnz  r2, quiet
        bra   loop
