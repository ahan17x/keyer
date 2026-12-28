; Synthetic speaker: a clock and a data line, data valid at the rising
; edge. Eleven data bits LSB first (seven of byte 0, four of byte 1) and a
; CRC-5 of them (polynomial x^5 + x^2 + 1, start value all ones, the result
; inverted), worked out bit by bit as the frame goes out.
.equ CK, uo2
.equ DO, uo3
        ldi   r1, 30            ; half a bit, in cycles
loop:   pop   r3
        andi  r3, 0x7F
        pop   r0
        andi  r0, 0x0F
        swap  r0
        shr   r0                ; to bits 7 to 10
        or    r3, r0
        ldi   r4, 0x1F
        sett  r1
        mov   r0, r3
        ldi   r2, 11
d1:     mov   r6, r0
        xor   r6, r4
        shr   r4
        shr   r6
        bcc   d2
        xori  r4, 0x14
d2:     call  bit
        djnz  r2, d1
        xori  r4, 0x1F
        mov   r0, r4
        ldi   r2, 5
c1:     call  bit
        djnz  r2, c1
        waitd 1
        clr   CK
        clr   DO
        waitd 12
        bra   loop
bit:    waitd 1
        clr   CK
        outr  DO, r0
        shr   r0
        waitd 1
        set   CK
        ret
