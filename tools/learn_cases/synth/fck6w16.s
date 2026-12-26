; Synthetic speaker: a fast clocked frame counted in slots, no timer. Half
; a clock period is 6 cycles (three slots). Select low, 16 bits MSB first,
; the data line changes one slot after the falling clock edge, select high.
.equ CS, uo2
.equ CK, uo3
.equ DO, uo4
        set   CS
loop:   pop   r0
        swap  r0                ; first byte is the high half
        pop   r3
        or    r0, r3
        ldi   r2, 16
        clr   CS
        shl   r0
        wrc   DO                ; the first bit, before the first rising edge
        nop
bit:    set   CK
        shl   r0
        nop
        clr   CK
        wrc   DO
        djnz  r2, bit
        set   CS
        delay 20
        bra   loop
