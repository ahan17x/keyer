; Synthetic speaker: select low, three bytes MSB first on a clock, then a
; CRC-16 of them that takes each byte LSB first, against the order on the
; wire (the reflected polynomial 0xA001, start value 0xFFFF), low byte
; first, select high.
.equ CS, uio1
.equ CK, uio2
.equ DO, uio3
        od    CS
        od    CK
        od    DO
        clr   CK
        ldi   r1, 36            ; half a bit, in cycles
        ldw   r6, 0xA001
loop:   pop   r0
        ldw   r4, 0xFFFF
        ldi   r3, 3
        sett  r1
        clr   CS
        bra   first
byte:   pop   r0
first:  xor   r4, r0
        ldi   r2, 8
c1:     shr   r4
        bcc   c2
        xor   r4, r6
c2:     djnz  r2, c1
        call  send
        djnz  r3, byte
        mov   r0, r4
        call  send
        mov   r0, r4
        swap  r0
        call  send
        waitd 2
        set   CS
        waitd 8
        bra   loop
send:   rev8  r0
        ldi   r2, 8
        waitd 4
s1:     outr  DO, r0
        shr   r0
        waitd 1
        set   CK
        waitd 1
        clr   CK
        djnz  r2, s1
        ret
