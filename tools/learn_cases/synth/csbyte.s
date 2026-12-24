; Synthetic speaker: select falls for every byte and rises after it; the
; clock idles low; 8 bits MSB first, each put out before the clock rises.
; A message is four bytes; the pause between bytes is shorter than the
; pause between messages.
.equ CS, uo2
.equ CK, uo3
.equ DO, uo4
        set   CS
loop:   ldi   r4, 4
byte:   pop   r0
        swap  r0
        ldi   r2, 8
        clr   CS
bit:    shl   r0
        wrc   DO
        delay 1
        set   CK
        delay 2
        clr   CK
        djnz  r2, bit
        clr   DO
        set   CS
        delay 6
        djnz  r4, byte
        delay 40
        bra   loop
