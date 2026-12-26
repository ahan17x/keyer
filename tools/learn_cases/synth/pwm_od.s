; Synthetic speaker: pulse width code on an open-drain line. A long low
; reset pulse, then three bytes LSB first; every bit starts with a falling
; edge, a one is a short low, a zero a long low.
.equ DQ, uio3
.equ US, 60                     ; one microsecond at 60 MHz
        od    DQ
        ldi   r1, US
loop:   pop   r0
        sett  r1
        clr   DQ
        waitd 200
        set   DQ
        waitd 200
        ldi   r3, 3
        bra   first
byte:   pop   r0
first:  ldi   r2, 8
bit:    clr   DQ
        shr   r0
        bcs   one
        waitd 60
        set   DQ
        waitd 10
        bra   next
one:    waitd 6
        set   DQ
        waitd 64
next:   djnz  r2, bit
        djnz  r3, byte
        waitd 100
        bra   loop
