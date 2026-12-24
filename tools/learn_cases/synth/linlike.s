; Synthetic speaker: a break, a sync byte, an identifier with two parity
; bits, two data bytes and a checksum (the sum of identifier byte and data
; with every carry added back in, inverted). Asynchronous NRZ, LSB first.
.equ TX, uo2
.equ DIV, 625                   ; 19200 baud at 12 MHz
        ldw   r1, DIV
        set   TX
loop:   pop   r3                ; identifier, 6 bits
        andi  r3, 0x3F
        mov   r4, r3            ; P0 = id0 ^ id1 ^ id2 ^ id4
        mov   r5, r3
        shr   r5
        xor   r4, r5
        shr   r5
        xor   r4, r5
        shr   r5
        shr   r5
        xor   r4, r5
        andi  r4, 1
        mov   r6, r3            ; P1 = !(id1 ^ id3 ^ id4 ^ id5)
        shr   r6
        mov   r5, r6
        shr   r5
        shr   r5
        xor   r6, r5
        shr   r5
        xor   r6, r5
        shr   r5
        xor   r6, r5
        xori  r6, 1
        andi  r6, 1
        swap  r4
        shr   r4
        shr   r4                ; P0 to bit 6
        swap  r6
        shr   r6                ; P1 to bit 7
        or    r3, r4
        or    r3, r6
        sett  r1
        clr   TX                ; break: 13 bit times low
        waitd 13
        set   TX
        waitd 1
        ldi   r0, 0x55
        call  send
        mov   r0, r3
        mov   r4, r3            ; checksum
        call  send
        pop   r0
        add   r4, r0
        call  send
        pop   r0
        add   r4, r0
        call  send
        mov   r5, r4
        swap  r5
        andi  r5, 0xFF
        andi  r4, 0xFF
        add   r4, r5
        mov   r5, r4
        swap  r5
        andi  r5, 0xFF
        andi  r4, 0xFF
        add   r4, r5
        xori  r4, 0xFF
        mov   r0, r4
        call  send
        bra   loop
send:   ldih  r0, 0xFF
        shl   r0
        ldi   r2, 10
        sett  r1
        waitd 1
        rcr   r0
s1:     wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, s1
        ret
