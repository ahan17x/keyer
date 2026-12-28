; Synthetic speaker: levels with bit stuffing. 16 data bits MSB first,
; a one is the line high for one bit time, a zero low. After five ones
; in a row a zero that is not data is put in, so no six bit times high
; follow each other within the data. A start mark (one bit time high,
; one low) comes first and an end mark (one low, one high) last; the
; line is low when idle.
.equ TX, uo5
.equ BIT, 160                   ; one bit time, in cycles
        ldi   r1, BIT
loop:   pop   r0
        swap  r0
        pop   r3
        or    r0, r3
        sett  r1
        set   TX
        waitd 1
        clr   TX
        ldi   r4, 0             ; ones in a row
        ldi   r2, 16
bit:    waitd 1
        shl   r0
        bcs   one
        clr   TX
        ldi   r4, 0
        bra   next
one:    set   TX
        inc   r4
        cmpi  r4, 5
        bne   next
        waitd 1                 ; five ones: a zero is put in
        clr   TX
        ldi   r4, 0
next:   djnz  r2, bit
        waitd 1
        clr   TX
        waitd 1
        set   TX
        waitd 1
        clr   TX
        waitd 10
        bra   loop
