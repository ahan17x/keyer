; Synthetic speaker: a small table code. Two bits pick one of four
; symbols of different lengths: 00 a short mark, 01 a long mark, 10 two
; short marks, 11 a short and a long mark. A mark is the line high; a
; short mark lasts one unit, a long one three; one unit low after every
; mark and two more after every symbol. One byte a message, its bit
; pairs from the low end. A start mark of two units comes first.
.equ TX, uo6
.equ UNIT, 250                  ; one unit, in cycles
        ldi   r1, UNIT
loop:   pop   r0
        sett  r1
        set   TX                ; start mark
        waitd 2
        clr   TX
        waitd 3
        ldi   r2, 4
sym:    mov   r4, r0
        andi  r4, 3
        shr   r0
        shr   r0
        cmpi  r4, 0
        beq   s0
        cmpi  r4, 1
        beq   s1
        cmpi  r4, 2
        beq   s2
        call  short
        call  long
        bra   gap
s2:     call  short
        call  short
        bra   gap
s1:     call  long
        bra   gap
s0:     call  short
gap:    waitd 2
        dec   r2
        bne   sym
        waitd 12
        bra   loop

short:  set   TX
        waitd 1
        clr   TX
        waitd 1
        ret
long:   set   TX
        waitd 3
        clr   TX
        waitd 1
        ret
