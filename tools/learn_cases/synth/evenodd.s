; Synthetic speaker: a strobe, a clock and a data line. Strobe high, three
; bytes LSB first (data valid at the rising clock edge), then two parity
; bits, the first over the even bits of the three bytes (bits 0, 2, 4, 6)
; and the second over the odd ones, strobe low.
.equ ST, uo2
.equ CK, uo3
.equ DO, uo4
        ldi   r1, 26            ; half a bit, in cycles
loop:   pop   r3
        pop   r4
        pop   r5
        mov   r6, r3
        xor   r6, r4
        xor   r6, r5
        mov   r0, r6
        shr   r0
        shr   r0
        shr   r0
        shr   r0
        xor   r6, r0
        mov   r0, r6
        shr   r0
        shr   r0
        xor   r6, r0            ; bit 0: parity of the even bits, bit 1: of the odd ones
        sett  r1
        set   ST
        mov   r0, r3
        ldi   r2, 8
        call  send
        mov   r0, r4
        ldi   r2, 8
        call  send
        mov   r0, r5
        ldi   r2, 8
        call  send
        mov   r0, r6
        ldi   r2, 2
        call  send
        waitd 1
        clr   CK
        clr   DO
        clr   ST
        waitd 9
        bra   loop
send:   waitd 1
        clr   CK
        outr  DO, r0
        shr   r0
        waitd 1
        set   CK
        djnz  r2, send
        ret
