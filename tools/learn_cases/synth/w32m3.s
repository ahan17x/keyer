; Synthetic speaker: one 32-bit word to a message. The clock idles high;
; select low, then 32 bits MSB first, each put out as the clock falls and
; taken as it rises; select high. Four bytes, most significant first.
.equ CS, uo2
.equ CK, uo3
.equ DO, uo4
        set   CS
        set   CK
loop:   pop   r0
        swap  r0
        pop   r3
        or    r0, r3
        pop   r4
        swap  r4
        pop   r3
        or    r4, r3
        clr   CS
        ldi   r2, 16
hi:     clr   CK
        shl   r0
        wrc   DO
        delay 2
        set   CK
        delay 2
        djnz  r2, hi
        ldi   r2, 16
lo:     clr   CK
        shl   r4
        wrc   DO
        delay 2
        set   CK
        delay 2
        djnz  r2, lo
        delay 1
        set   CS
        clr   DO
        delay 30
        bra   loop
