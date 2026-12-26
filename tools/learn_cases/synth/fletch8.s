; Synthetic speaker: a clock and a data line, LSB first, data changes while
; the clock is low. Four data bytes and two check bytes: the sum of the
; bytes modulo 256, and the sum of the running sums modulo 256.
.equ CK, uo2
.equ DO, uo3
        ldi   r1, 24            ; half a bit, in cycles
loop:   ldi   r4, 0
        ldi   r5, 0
        ldi   r3, 4
        pop   r0
        sett  r1
        bra   first
byte:   pop   r0
first:  add   r4, r0
        add   r5, r4
        call  send
        djnz  r3, byte
        mov   r0, r4
        call  send
        mov   r0, r5
        call  send
        clr   DO
        waitd 10
        bra   loop
send:   ldi   r2, 8
s1:     outr  DO, r0
        shr   r0
        waitd 1
        set   CK
        waitd 1
        clr   CK
        djnz  r2, s1
        ret
