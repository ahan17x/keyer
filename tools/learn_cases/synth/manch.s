; Synthetic speaker: Manchester code, six preamble ones, a zero as sync,
; then 16 data bits MSB first. A one is low then high, a zero high then low.
.equ TX, uo6
.equ HALF, 301                  ; half a bit, in cycles (odd on purpose)
        ldw   r1, HALF
loop:   pop   r0
        swap  r0
        pop   r3
        or    r0, r3
        sett  r1
        ldi   r2, 6
pre:    clr   TX
        waitd 1
        set   TX
        waitd 1
        djnz  r2, pre
        set   TX                ; sync: a zero
        waitd 1
        clr   TX
        waitd 1
        ldi   r2, 16
bit:    shl   r0
        bcs   one
        set   TX
        waitd 1
        clr   TX
        bra   next
one:    clr   TX
        waitd 1
        set   TX
next:   waitd 1
        djnz  r2, bit
        clr   TX                ; idle low
        waitd 6
        bra   loop
