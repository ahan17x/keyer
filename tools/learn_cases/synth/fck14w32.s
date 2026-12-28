; Synthetic speaker: select low, 32 bits MSB first on a clock with a half
; period of 14 cycles (on the timer), select high. Data changes with the
; rising edge (one slot after it) and is taken on the falling edge. The
; four bytes are fetched one at a time between bits.
.equ CS, uo2
.equ CK, uo3
.equ DO, uo4
        ldi   r1, 14
        set   CS
loop:   ldi   r4, 4
        sett  r1
        clr   CS
byte:   pop   r0
        swap  r0
        ldi   r2, 8
bit:    waitd 1
        set   CK
        shl   r0
        wrc   DO
        waitd 1
        clr   CK
        djnz  r2, bit
        dec   r4
        bne   byte
        waitd 1
        clr   DO
        set   CS
        waitd 8
        bra   loop
