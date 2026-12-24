; Synthetic speaker: a bit clock and a word select that never stop; 32-bit
; words, MSB first, left and right in turn on the data line. A word is
; four inbox bytes, taken when the word begins if they are there
; (non-blocking); otherwise the word is 0. The second thread is the clock.
.equ BCK, uo2
.equ WS, uo3
.equ SD, uo4
        start
        rds   r7
        andi  r7, 0x40
        bne   clock
        ldi   r1, 40            ; one bit, in cycles
        ldi   r5, 0             ; the word select level: left first
        sett  r1
word:   outr  WS, r5
        xori  r5, 1
        ldi   r0, 0
        ldi   r4, 0
        popnb r0
        bcc   send
        swap  r0
        pop   r3
        or    r0, r3
        pop   r4
        swap  r4
        pop   r3
        or    r4, r3
send:   ldi   r2, 16
b1:     waitd 1
        shl   r0
        wrc   SD
        djnz  r2, b1
        ldi   r2, 16
b2:     waitd 1
        shl   r4
        wrc   SD
        djnz  r2, b2
        bra   word
clock:  set   BCK
        delay 8
        clr   BCK
        delay 7
        bra   clock
