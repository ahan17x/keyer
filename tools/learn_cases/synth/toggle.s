; Synthetic speaker: a pulse distance frame with a toggle bit. The line
; idles high. A start pulse (low 6 units, high 3), then a toggle bit and
; one byte, MSB first: for every bit a low pulse of one unit and a pause
; of one unit (0) or three (1); a stop pulse. The toggle bit is 0 in the
; first message after the start and changes with every message.
.equ TX, uo2
.equ T, 300                     ; the unit, in cycles
        ldw   r1, T
        ldi   r5, 0             ; the toggle bit
        set   TX
loop:   pop   r0
        swap  r0
        shr   r0                ; the byte in bits 14..7
        mov   r3, r5
        swap  r3
        shl   r3
        shl   r3
        shl   r3
        shl   r3
        shl   r3
        shl   r3
        shl   r3                ; the toggle bit in bit 15
        or    r0, r3
        xori  r5, 1
        sett  r1
        clr   TX
        waitd 6
        set   TX
        waitd 3
        ldi   r2, 9
bit:    clr   TX
        waitd 1
        set   TX
        shl   r0
        bcc   zero
        waitd 2
zero:   waitd 1
        djnz  r2, bit
        clr   TX
        waitd 1
        set   TX
        waitd 40
        bra   loop
