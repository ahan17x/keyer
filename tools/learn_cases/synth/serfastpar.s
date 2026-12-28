; Synthetic speaker (docs/LEARN.md, learner development): asynchronous
; serial with even parity (8E1) as fast as a software loop sends it, four
; slots (eight cycles) a bit. The loop has no room to work the parity out,
; so it is folded out of the byte before the character starts and sent
; from the same shift register. Three characters a message.
.equ TX, uo6
        ldi   r1, 8
        set   TX                ; idle high
loop:   pop   r0
        mov   r5, r0            ; parity of the byte into bit 0 of r5
        swap  r5
        shr   r5
        shr   r5
        shr   r5
        shr   r5                ; r5 = r0 << 4
        xor   r5, r0
        mov   r6, r5
        shr   r6
        shr   r6
        xor   r5, r6
        mov   r6, r5
        shr   r6
        xor   r5, r6            ; bit 4 = parity of bits 0 to 7
        shr   r5
        shr   r5
        shr   r5
        shr   r5
        andi  r5, 1
        ori   r5, 0xFE          ; parity, and ones above it: stop bit and idle
        swap  r5
        or    r0, r5
        shl   r0                ; bit 0 = start bit, 8:1 data, 9 parity, 10 stop
        ldi   r2, 11
        sett  r1
        waitd 1
        rcr   r0
bit:    wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, bit
        bra   loop
