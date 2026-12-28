; Synthetic speaker: as fast as a slot-counted loop goes with a square
; clock: half a clock period is 6 cycles, 32 bits MSB first in two halves
; of 16 with no pause between them (the last bit of the first half is
; written out by hand so that the second half is loaded in its spare
; slots). Select low for the word.
.equ CS, uo2
.equ CK, uo3
.equ DO, uo4
        set   CS
loop:   pop   r0
        swap  r0
        pop   r3
        or    r0, r3            ; bits 31..16
        pop   r3
        swap  r3
        pop   r4
        or    r3, r4            ; bits 15..0
        ldi   r2, 15
        clr   CS
        shl   r0
        wrc   DO
        nop
h1:     set   CK
        shl   r0
        nop
        clr   CK
        wrc   DO
        djnz  r2, h1
        set   CK                ; bit 16 is clocked; bit 17 comes from the second half
        shl   r3
        ldi   r2, 16
        clr   CK
        wrc   DO
        mov   r0, r3
h2:     set   CK
        shl   r0
        nop
        clr   CK
        wrc   DO
        djnz  r2, h2
        set   CS
        delay 20
        bra   loop
