; Synthetic speaker: a 4-bit parallel bus with a strobe. Two bytes, high
; nibble first; the four data pins change in the same cycle (OUTB), then
; the strobe pulses.
.equ E, uio4
        ldi   r1, 100
        ldi   r5, 0
        outb  r5
        oen   0
        oen   1
        oen   2
        oen   3
        oen   4
loop:   pop   r0
        pop   r3
        sett  r1
        call  byte
        mov   r0, r3
        call  byte
        waitd 4
        bra   loop
byte:   mov   r4, r0
        swap  r4
        rev8  r4                ; high nibble, reversed twice below: plain shifts instead
        mov   r4, r0
        shr   r4
        shr   r4
        shr   r4
        shr   r4
        call  nib
        mov   r4, r0
        andi  r4, 0x0F
nib:    outb  r4
        waitd 1
        set   E
        waitd 1
        clr   E
        waitd 1
        ret
