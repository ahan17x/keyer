; Synthetic speaker: select low, a header byte (seven address bits under an
; odd parity bit), two data bytes and a checksum (with it, the bytes sent
; add up to 0 modulo 256), MSB first on a clock, select high.
.equ CS, uio4
.equ CK, uio5
.equ DO, uio6
        od    CS
        od    CK
        od    DO
        clr   CK
        ldi   r1, 20            ; half a bit, in cycles
loop:   pop   r3
        andi  r3, 0x7F
        mov   r4, r3            ; the parity of the seven bits into bit 0 of r4
        mov   r5, r3
        shr   r5
        shr   r5
        shr   r5
        shr   r5
        xor   r4, r5
        mov   r5, r4
        shr   r5
        shr   r5
        xor   r4, r5
        mov   r5, r4
        shr   r5
        xor   r4, r5
        xori  r4, 1             ; odd parity
        andi  r4, 1
        swap  r4
        shr   r4                ; to bit 7
        or    r3, r4
        ldi   r4, 0             ; the sum of what is sent
        sett  r1
        clr   CS
        waitd 1
        mov   r0, r3
        call  send
        pop   r0
        call  send
        pop   r0
        call  send
        neg   r4
        mov   r0, r4
        call  send
        set   CS
        waitd 6
        bra   loop
send:   add   r4, r0
        rev8  r0
        ldi   r2, 8
s1:     outr  DO, r0
        shr   r0
        waitd 1
        set   CK
        waitd 1
        clr   CK
        djnz  r2, s1
        ret
