; Synthetic speaker: a time code. The line idles high; every bit is a cell
; of five units that begins with a low pulse, one unit long for a 0 and two
; for a 1. A marker (four units low), then three groups, LSB first, each
; closed by its own even parity bit: seven bits, six bits, and thirteen
; bits (a byte and five bits of the next).
.equ TX, uo7
.equ UNIT, 300
        ldw   r1, UNIT
        set   TX
loop:   pop   r3
        pop   r4
        pop   r5
        pop   r6
        sett  r1
        clr   TX
        waitd 4
        set   TX
        waitd 1
        ldi   r7, 0
        mov   r0, r3
        ldi   r2, 7
        call  bits
        call  par
        mov   r0, r4
        ldi   r2, 6
        call  bits
        call  par
        mov   r0, r5
        ldi   r2, 8
        call  bits
        mov   r0, r6
        ldi   r2, 5
        call  bits
        call  par
        waitd 10
        bra   loop
par:    mov   r0, r7            ; the parity collected in bit 0 of r7 goes out as one more bit
        andi  r0, 1
        mov   r7, r0            ; and leaves r7 clear for the next group
        ldi   r2, 1
bits:   xor   r7, r0
        clr   TX
        waitd 1
        shr   r0
        bcs   b1
        set   TX
b1:     waitd 1
        set   TX
        waitd 3
        djnz  r2, bits
        ret
