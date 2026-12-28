; Synthetic speaker: Manchester code on one wire: four preamble ones, a
; fixed word of 16 bits, then 16 data bits, all MSB first. A one is low
; then high, a zero high then low. The fixed word goes out through the
; same routine as the data.
.equ TX, uo6
.equ HALF, 300                  ; half a bit, in cycles
        ldw   r1, HALF
loop:   pop   r3
        swap  r3
        pop   r0
        or    r3, r0
        sett  r1
        ldi   r2, 4
pre:    clr   TX
        waitd 1
        set   TX
        waitd 1
        djnz  r2, pre
        ldw   r0, 0x2DD4        ; the fixed word
        call  word
        mov   r0, r3
        call  word
        clr   TX                ; idle low
        waitd 6
        bra   loop
word:   ldi   r2, 16
bit:    shl   r0
        bcs   one
        set   TX
        waitd 1
        clr   TX
        bra   next
one:    clr   TX
        waitd 1
        set   TX
next:   waitd 1
        djnz  r2, bit
        ret
