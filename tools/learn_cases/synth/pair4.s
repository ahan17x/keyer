; Synthetic speaker: two bits pick one of four line patterns of four
; chips each: 00 high high low low, 01 high low high low, 10 high low
; low high, 11 low high high low. Two bytes a message, bit pairs from
; the high end. A preamble (two chips high, two low) comes first; the
; line is low when idle.
.equ TX, uo2
.equ CHIP, 120                  ; one chip, in cycles
        ldi   r1, CHIP
loop:   pop   r0
        swap  r0
        pop   r3
        or    r0, r3
        sett  r1
        set   TX
        waitd 2
        clr   TX
        waitd 1
        ldi   r2, 8
sym:    ldi   r4, 0             ; the next two bits
        shl   r0
        rcl   r4
        shl   r0
        rcl   r4
        ldi   r5, 0x3           ; the chips, the first in bit 0
        cmpi  r4, 0
        beq   go
        ldi   r5, 0x5
        cmpi  r4, 1
        beq   go
        ldi   r5, 0x9
        cmpi  r4, 2
        beq   go
        ldi   r5, 0x6
go:     ldi   r3, 4
chip:   waitd 1
        shr   r5
        wrc   TX
        djnz  r3, chip
        dec   r2
        bne   sym
        waitd 1
        clr   TX
        waitd 10
        bra   loop
