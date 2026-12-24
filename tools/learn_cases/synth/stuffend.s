; Synthetic speaker: levels with bit stuffing and no end mark. A start
; bit (high), then 16 data bits LSB first, a one high and a zero low for
; one bit time each; after five ones in a row (the start bit counts) a
; zero that is not data is put in. After the last bit the line goes back
; low, where it rests: zeros at the end of a message cannot be told from
; the rest.
.equ TX, uo2
.equ BIT, 140                   ; one bit time, in cycles
        ldi   r1, BIT
loop:   pop   r0
        pop   r3
        swap  r3
        or    r0, r3
        sett  r1
        set   TX
        ldi   r4, 1             ; ones in a row
        ldi   r2, 16
bit:    waitd 1
        shr   r0
        wrc   TX
        bcs   one
        ldi   r4, 0
        bra   next
one:    inc   r4
        cmpi  r4, 5
        bne   next
        waitd 1                 ; five ones: a zero is put in
        clr   TX
        ldi   r4, 0
next:   djnz  r2, bit
        waitd 1
        clr   TX
        waitd 10
        bra   loop
