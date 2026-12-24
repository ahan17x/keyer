; Synthetic speaker: the tightest clocked loop with a counter: five slots a
; bit (10 cycles), the clock high for one slot. Select low, 16 bits MSB
; first, select high.
.equ CS, uo2
.equ CK, uo3
.equ DO, uo4
        set   CS
loop:   pop   r0
        swap  r0
        pop   r3
        or    r0, r3
        ldi   r2, 16
        clr   CS
bit:    shl   r0
        wrc   DO
        set   CK
        clr   CK
        djnz  r2, bit
        clr   DO
        set   CS
        delay 20
        bra   loop
