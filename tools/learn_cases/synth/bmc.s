; Synthetic speaker: biphase mark code. The line changes at the start of
; every bit and once more in the middle of a one. Four zeros as a
; preamble, then 16 data bits LSB first. The line is left where it is.
.equ TX, uo2
.equ HALF, 150                  ; half a bit, in cycles
        ldi   r1, HALF
        ldi   r5, 0             ; the line's level
loop:   pop   r0
        pop   r3
        swap  r3
        or    r0, r3
        sett  r1
        ldi   r2, 4
pre:    xori  r5, 1
        outr  TX, r5
        waitd 2
        djnz  r2, pre
        ldi   r2, 16
bit:    xori  r5, 1
        outr  TX, r5
        waitd 1
        shr   r0
        bcc   nomid
        xori  r5, 1
        outr  TX, r5
nomid:  waitd 1
        djnz  r2, bit
        waitd 8
        bra   loop
