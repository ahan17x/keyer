; Synthetic speaker: a bit is one of two shapes with different numbers of
; pulses. A zero is one pulse: low for two units, high for one. A one is
; two pulses: low one unit, high one, low one, high two. The line is high
; when idle. A start (low four units, high two), then 8 bits MSB first,
; then a closing pulse of one unit.
.equ TX, uio3
.equ UNIT, 300                  ; one unit, in cycles
        od    TX
        ldw   r1, UNIT
loop:   pop   r0
        swap  r0
        sett  r1
        clr   TX
        waitd 4
        set   TX
        waitd 2
        ldi   r2, 8
bit:    shl   r0
        bcs   one
        clr   TX
        waitd 2
        set   TX
        waitd 1
        bra   next
one:    clr   TX
        waitd 1
        set   TX
        waitd 1
        clr   TX
        waitd 1
        set   TX
        waitd 2
next:   djnz  r2, bit
        clr   TX
        waitd 1
        set   TX
        waitd 12
        bra   loop
