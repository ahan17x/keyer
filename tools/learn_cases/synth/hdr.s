; Synthetic speaker: a fixed command and dummy clocks around the data.
; Select low; the command 0xA6, MSB first; two message bytes MSB first;
; then four more clock pulses with the data line low; select high. The
; data line is put out before the clock rises.
.equ CS, uo2
.equ CK, uo3
.equ DO, uo4
        set   CS
loop:   pop   r3
        pop   r4
        clr   CS
        ldw   r0, 0xA600
        call  byte
        mov   r0, r3
        swap  r0
        call  byte
        mov   r0, r4
        swap  r0
        call  byte
        clr   DO
        ldi   r2, 4
dummy:  delay 2
        set   CK
        delay 2
        clr   CK
        djnz  r2, dummy
        set   CS
        delay 30
        bra   loop
byte:   ldi   r2, 8
bit:    shl   r0
        wrc   DO
        delay 1
        set   CK
        delay 2
        clr   CK
        djnz  r2, bit
        ret
