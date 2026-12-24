; Synthetic speaker: a bit clock and a word select that never stop; 16-bit
; words, MSB first, left and right in turn on the data line. A word is two
; inbox bytes, taken when the word begins if they are there (non-blocking);
; otherwise the word is 0. The second thread is the clock.
.equ BCK, uo2
.equ WS, uo3
.equ SD, uo4
        start                   ; thread 1 starts at word 0 too
        rds   r7
        andi  r7, 0x40          ; which thread am I
        bne   clock
        ldi   r1, 32            ; one bit, in cycles
        ldi   r5, 0             ; the word select level: left first
        sett  r1
word:   outr  WS, r5
        xori  r5, 1
        ldi   r0, 0
        popnb r0
        bcc   send              ; nothing waits: an idle word
        swap  r0
        pop   r3
        or    r0, r3
send:   ldi   r2, 16
bit:    waitd 1
        shl   r0
        wrc   SD
        djnz  r2, bit
        bra   word
clock:  set   BCK
        delay 6
        clr   BCK
        delay 5
        bra   clock
