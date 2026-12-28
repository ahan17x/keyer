; Synthetic speaker: clock, data and a latch, no select. Half a clock
; period is 8 cycles (four slots), counted in slots. 32 bits LSB first in
; two halves of 16; between the halves the clock stays high four slots
; longer while the second half is fetched. After the word the latch
; pulses high.
.equ CK, uo2
.equ DO, uo3
.equ LAT, uo4
loop:   pop   r0
        pop   r3
        swap  r3
        or    r0, r3            ; bits 15..0
        pop   r3
        pop   r4
        swap  r4
        or    r3, r4            ; bits 31..16
        ldi   r4, 2
half:   ldi   r2, 16
bit:    shr   r0
        clr   CK
        wrc   DO
        nop
        nop
        set   CK
        nop
        djnz  r2, bit
        mov   r0, r3
        dec   r4
        bne   half
        nop
        clr   CK
        clr   DO
        set   LAT
        delay 5
        clr   LAT
        delay 30
        bra   loop
