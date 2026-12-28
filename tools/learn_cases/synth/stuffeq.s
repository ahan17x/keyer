; Synthetic speaker: levels with bit stuffing of either level. A start
; bit (high), then 16 data bits MSB first, a one high and a zero low for
; one bit time. After five equal levels in a row (the start bit counts)
; the other level is put in for one bit time; it counts as the first of
; the next run. An end mark follows (low, high, each one bit time); the
; line is low when idle.
.equ TX, uo3
.equ BIT, 100                   ; one bit time, in cycles
        ldi   r1, BIT
loop:   pop   r0
        swap  r0
        pop   r3
        or    r0, r3
        sett  r1
        set   TX
        ldi   r5, 1             ; the level sent last
        ldi   r4, 1             ; equal levels in a row
        ldi   r2, 16
bit:    waitd 1
        ldi   r6, 0
        shl   r0
        rcl   r6
        outr  TX, r6
        cmp   r6, r5
        beq   same
        mov   r5, r6
        ldi   r4, 1
        bra   next
same:   inc   r4
        cmpi  r4, 5
        bne   next
        waitd 1                 ; five equal: the other level is put in
        xori  r5, 1
        outr  TX, r5
        ldi   r4, 1
next:   dec   r2
        bne   bit
        waitd 1
        clr   TX
        waitd 1
        set   TX
        waitd 1
        clr   TX
        waitd 10
        bra   loop
