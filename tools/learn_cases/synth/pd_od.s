; Synthetic speaker: pulse distance code on an open-drain line (pulled up).
; Two start pulses (low 4 units, high 2, low 2, high 4), then two bytes,
; MSB first: for every bit a low pulse of one unit and a pause of two
; units (1) or one (0); a stop pulse of three units.
.equ DQ, uio5
.equ T, 300                     ; the unit, in cycles
        od    DQ
        ldw   r1, T
loop:   pop   r0
        pop   r3
        swap  r0
        or    r0, r3
        sett  r1
        clr   DQ
        waitd 4
        set   DQ
        waitd 2
        clr   DQ
        waitd 2
        set   DQ
        waitd 4
        ldi   r2, 16
bit:    clr   DQ
        waitd 1
        set   DQ
        shl   r0
        bcc   zero
        waitd 1
zero:   waitd 1
        djnz  r2, bit
        clr   DQ
        waitd 3
        set   DQ
        waitd 30
        bra   loop
