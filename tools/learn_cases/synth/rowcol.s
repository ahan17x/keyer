; Synthetic speaker: Manchester code (a one is high then low). Five ones as
; a header, then three bytes as six rows of four bits, MSB first, each row
; followed by its even parity; then four column parities and a zero.
.equ TX, uo5
.equ HALF, 250                  ; half a bit, in cycles
        ldi   r1, HALF
loop:   pop   r3
        swap  r3
        pop   r0
        or    r3, r0            ; r3: bytes 0 and 1
        pop   r4                ; byte 2
        mov   r7, r3
        swap  r7
        xor   r7, r3
        xor   r7, r4            ; low byte: the XOR of the three bytes
        mov   r0, r7
        shr   r0
        shr   r0
        shr   r0
        shr   r0
        xor   r7, r0            ; low half: the column parities
        swap  r4                ; r3:r4 is 24 bits, the first on top
        sett  r1
        ldi   r2, 5
hdr:    ldi   r0, 1
        call  mbit
        djnz  r2, hdr
        ldi   r6, 6
row:    ldi   r5, 0             ; row parity
        ldi   r2, 4
rbit:   shl   r4
        rcl   r3
        ldi   r0, 0
        rcl   r0
        xor   r5, r0
        call  mbit
        djnz  r2, rbit
        mov   r0, r5
        call  mbit
        djnz  r6, row
        swap  r7
        shl   r7
        shl   r7
        shl   r7
        shl   r7                ; the column parities on top
        ldi   r2, 4
cbit:   shl   r7
        ldi   r0, 0
        rcl   r0
        call  mbit
        djnz  r2, cbit
        ldi   r0, 0
        call  mbit
        clr   TX
        waitd 8
        bra   loop
mbit:   outr  TX, r0
        waitd 1
        xori  r0, 1
        outr  TX, r0
        xori  r0, 1
        waitd 1
        ret
