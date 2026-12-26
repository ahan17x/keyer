; Synthetic speaker: a clock that rests high, half a period 12 cycles (on
; the timer). Two bytes, each framed by its own select pulse, LSB first;
; data changes after the falling edge and is taken on the rising edge.
.equ CS, uio0
.equ CK, uio1
.equ DO, uio2
        ldi   r1, 12
        ldi   r5, 0x03          ; select high, clock high, data low
        outb  r5
        ldi   r5, 0x07
        outoe r5
loop:   ldi   r4, 2
byte:   pop   r0
        ldi   r2, 8
        sett  r1
        clr   CS
bit:    waitd 1
        clr   CK
        shr   r0
        wrc   DO
        waitd 1
        set   CK
        djnz  r2, bit
        waitd 1
        clr   DO
        set   CS
        waitd 2
        dec   r4
        bne   byte
        waitd 6
        bra   loop
