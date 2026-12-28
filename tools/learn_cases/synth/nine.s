; Synthetic speaker: 9-bit words on clock and data, select around the
; message. Every byte is sent as a flag bit and then its 8 bits MSB
; first; the flag is 0 for the first byte of a message (a command) and 1
; for the others (its data). A message is three bytes.
.equ CS, uo2
.equ CK, uo3
.equ DO, uo4
        set   CS
loop:   pop   r0
        swap  r0
        clr   CS
        clr   DO                ; the first byte is a command
        call  word
        pop   r0
        swap  r0
        set   DO
        call  word
        pop   r0
        swap  r0
        set   DO
        call  word
        clr   DO
        set   CS
        delay 30
        bra   loop
word:   ldi   r2, 8
        delay 1
        set   CK
        delay 2
        clr   CK
bit:    shl   r0
        wrc   DO
        delay 1
        set   CK
        delay 2
        clr   CK
        djnz  r2, bit
        ret
