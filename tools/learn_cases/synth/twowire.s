; Synthetic speaker: two lines that idle high, one low pulse per bit on the
; first line for a zero and on the second for a one. An even parity bit
; over the first 12 data bits, 24 data bits MSB first, an odd parity bit
; over the last 12.
.equ D0, uio4
.equ D1, uio5
        od    D0
        od    D1
        ldi   r1, 50            ; pulse width, in cycles
loop:   pop   r0
        pop   r3
        pop   r4
        mov   r5, r3
        andi  r5, 0xF0
        xor   r5, r0
        call  par
        sett  r1
        shr   r5                ; even parity of the first half
        call  sendbit
        swap  r0                ; 24 bits in r0 (high byte) and r3:r4
        or    r0, r3
        swap  r4
        ldi   r2, 16
b1:     shl   r0
        call  sendbit
        djnz  r2, b1
        mov   r0, r4
        ldi   r2, 8
b2:     shl   r0
        call  sendbit
        djnz  r2, b2
        swap  r4
        mov   r5, r3
        andi  r5, 0x0F
        xor   r5, r4
        call  par
        xori  r5, 1             ; odd parity of the second half
        sett  r1
        waitd 2
        shr   r5
        call  sendbit
        waitd 40
        bra   loop
sendbit:
        bcs   s1
        clr   D0
        waitd 1
        set   D0
        bra   s2
s1:     clr   D1
        waitd 1
        set   D1
s2:     waitd 7
        ret
par:    mov   r6, r5            ; parity of the low byte of r5 into bit 0
        shr   r6
        shr   r6
        shr   r6
        shr   r6
        xor   r5, r6
        mov   r6, r5
        shr   r6
        shr   r6
        xor   r5, r6
        mov   r6, r5
        shr   r6
        xor   r5, r6
        andi  r5, 1
        ret
