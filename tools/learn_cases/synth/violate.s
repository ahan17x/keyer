; Synthetic speaker: a two-level code with marks that break its rule.
; A bit is two halves: a one is high then low, a zero low then high.
; Start of frame: three halves high, three halves low (no bit looks like
; that). 12 data bits MSB first (the low four bits of the first byte,
; then the second byte). After the last bit the line stays where that
; bit left it for one more half and is then driven low: a fall that only
; a last bit of zero makes. End mark: two halves high, then low.
.equ TX, uo5
.equ HALF, 180
        ldi   r1, HALF
loop:   pop   r0
        andi  r0, 15
        swap  r0
        pop   r3
        or    r0, r3
        shl   r0
        shl   r0
        shl   r0
        shl   r0
        sett  r1
        set   TX
        waitd 3
        clr   TX
        waitd 3
        ldi   r2, 12
bit:    shl   r0
        bcs   one
        clr   TX
        waitd 1
        set   TX
        bra   next
one:    set   TX
        waitd 1
        clr   TX
next:   waitd 1
        djnz  r2, bit
        waitd 1                 ; the last half stays one half longer
        clr   TX                ; then low: a fall only after a zero
        waitd 2
        set   TX                ; end mark: two halves high
        waitd 2
        clr   TX
        waitd 9
        bra   loop
