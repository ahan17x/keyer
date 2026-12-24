; Synthetic speaker: a bit clock and a word select that never stop. A
; frame is 64 bit clocks: word select high for 32 (left), low for 32
; (right). Each half carries a 24-bit word, MSB first, starting one bit
; clock after the word select changes; the rest of the half is 0. A word
; is three inbox bytes, taken when its half begins if they are there
; (non-blocking); otherwise the word is 0. The second thread is the clock.
.equ BCK, uo2
.equ WS, uo3
.equ SD, uo4
        start
        rds   r7
        andi  r7, 0x40
        bne   clock
        ldi   r1, 28            ; one bit, in cycles
        sett  r1
frame:  waitd 1
        set   WS
        call  half
        waitd 1
        clr   WS
        call  half
        bra   frame
half:   ldi   r0, 0
        ldi   r4, 0
        popnb r0
        bcc   h1
        swap  r0
        pop   r3
        or    r0, r3
        pop   r4
        swap  r4
h1:     ldi   r2, 16
b1:     waitd 1
        shl   r0
        wrc   SD
        djnz  r2, b1
        ldi   r2, 8
b2:     waitd 1
        shl   r4
        wrc   SD
        djnz  r2, b2
        waitd 1
        clr   SD
        waitd 6
        ret
clock:  set   BCK
        delay 5
        clr   BCK
        delay 4
        bra   clock
