; Synthetic speaker: two 16-bit words to a message, on clock and data,
; with a word-select line that is low for the first word and high for the
; second and goes back low after the message. The clock runs only while
; a message is sent. LSB first; data and word select change as the clock
; falls.
.equ CK, uo2
.equ WS, uo3
.equ SD, uo4
loop:   pop   r0
        pop   r3
        swap  r3
        or    r0, r3
        call  word
        pop   r0
        pop   r3
        swap  r3
        or    r0, r3
        set   WS
        call  word
        clr   WS
        clr   SD
        delay 30
        bra   loop
word:   ldi   r2, 16
bit:    shr   r0
        wrc   SD
        delay 2
        set   CK
        delay 3
        clr   CK
        djnz  r2, bit
        ret
