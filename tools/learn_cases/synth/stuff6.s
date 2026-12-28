; Synthetic speaker: a zero is a change of the line at the start of its
; bit time, a one is no change; four bytes, each LSB first. After six ones
; in a row a zero that is not data is put in (a change), so the line
; never rests longer than seven bit times within the data. Before the
; data come four changes one bit time apart; after it the line is taken
; low for two bit times and then rests high.
.equ TX, uo6
.equ BIT, 120                   ; one bit time, in cycles
        ldi   r1, BIT
        ldi   r5, 1             ; the line's level
        set   TX
loop:   pop   r0
        sett  r1
        ldi   r2, 4
sync:   xori  r5, 1
        outr  TX, r5
        waitd 1
        djnz  r2, sync
        ldi   r4, 0             ; ones in a row
        ldi   r6, 4
        bra   first
byte:   pop   r0
first:  ldi   r2, 8
bit:    shr   r0
        bcs   one
        xori  r5, 1             ; a zero: change
        outr  TX, r5
        ldi   r4, 0
        bra   next
one:    inc   r4
        cmpi  r4, 6
        bne   next
        waitd 1                 ; six ones: a change is put in
        xori  r5, 1
        outr  TX, r5
        ldi   r4, 0
next:   waitd 1
        djnz  r2, bit
        dec   r6
        bne   byte
        clr   TX
        waitd 2
        set   TX
        ldi   r5, 1
        waitd 10
        bra   loop
