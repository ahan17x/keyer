; Synthetic speaker: a position sensor read out on a clock and a data line.
; A 12-bit position (four bits of byte 0 above byte 1) is sent in Gray code
; (each bit XORed with the bit above it), MSB first; data changes just
; after the clock rises, the clock rests high, and a low bit ends the frame.
.equ CK, uo5
.equ DO, uo6
        ldi   r1, 32            ; half a bit, in cycles
        set   CK
loop:   pop   r3
        andi  r3, 15
        swap  r3
        pop   r0
        or    r3, r0            ; the position
        mov   r0, r3
        shr   r0
        xor   r3, r0            ; in Gray code
        shl   r3
        shl   r3
        shl   r3
        shl   r3                ; its top bit on top of the register
        sett  r1
        ldi   r2, 12
b1:     waitd 1
        clr   CK
        waitd 1
        set   CK
        shl   r3
        wrc   DO
        djnz  r2, b1
        waitd 1
        clr   CK
        waitd 1
        set   CK
        clr   DO
        waitd 8
        bra   loop
