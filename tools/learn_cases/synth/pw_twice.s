; Synthetic speaker: a pulse width frame sent twice. The line idles low.
; A frame is a start pulse of 8 units and a pause of 4, then two bytes,
; LSB first: for every bit a high pulse of one unit (0) or three (1) and
; a pause of one unit. The frame is sent, then 40 units of quiet, then the
; same frame again; then 120 units of quiet.
.equ TX, uo6
.equ T, 240                     ; the unit, in cycles
        ldi   r1, T
loop:   pop   r3
        pop   r4
        swap  r4
        or    r3, r4            ; both bytes, kept for the second frame
        ldi   r5, 2
        sett  r1
frame:  mov   r0, r3
        set   TX
        waitd 8
        clr   TX
        waitd 4
        ldi   r2, 16
bit:    set   TX
        shr   r0
        bcc   zero
        waitd 2
zero:   waitd 1
        clr   TX
        waitd 1
        djnz  r2, bit
        waitd 40
        djnz  r5, frame
        waitd 80
        bra   loop
