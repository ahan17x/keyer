; Synthetic speaker: one-of-four pulse position. Two bits are sent as one
; short high pulse in one of four slots: 00 in the first, 11 in the last.
; Two bytes a message, bit pairs from the low end of each byte. A start
; mark (the line high for two slots, low for two) comes first.
.equ TX, uo7
.equ SLOT, 160                  ; one slot, in cycles
.equ PW, 29                     ; a pulse lasts 2 * (PW + 1) cycles
        ldi   r1, SLOT
loop:   pop   r0
        pop   r3
        swap  r3
        or    r0, r3
        sett  r1
        set   TX
        waitd 2
        clr   TX
        waitd 1
        ldi   r2, 8
sym:    mov   r4, r0
        andi  r4, 3
        shr   r0
        shr   r0
        ldi   r5, 4
slot:   waitd 1
        cmpi  r4, 0
        bne   skip
        set   TX
        delay PW
        clr   TX
skip:   dec   r4
        djnz  r5, slot
        djnz  r2, sym
        waitd 10
        bra   loop
