; Synthetic speaker: a bit on every clock edge. Select low; 16 bits MSB
; first, one put out before each change of the clock, rising and falling
; in turn; select high.
.equ CS, uo2
.equ CK, uo3
.equ DQ, uo4
        set   CS
loop:   pop   r0
        swap  r0
        pop   r3
        or    r0, r3
        clr   CS
        ldi   r2, 8
pair:   shl   r0
        wrc   DQ
        delay 1
        set   CK
        delay 1
        shl   r0
        wrc   DQ
        delay 1
        clr   CK
        djnz  r2, pair
        delay 2
        clr   DQ
        set   CS
        delay 30
        bra   loop
