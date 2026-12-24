; Synthetic speaker: a fast asynchronous line, 2.5 Mbit/s at 60 MHz. Six
; bytes, each a start bit (low), 8 data bits MSB first and a stop bit, with
; the line idle for ten more bit times between bytes (the CRC of the byte
; is worked out there); then a CRC-24 of the six bytes (polynomial
; 0x800063, start value 0, the result inverted), high byte first.
.equ TX, uo3
.equ DIV, 24
        ldi   r1, DIV
        set   TX
loop:   pop   r0
        ldi   r4, 0             ; the CRC, kept left-aligned in r4:r5
        ldi   r5, 0
        ldi   r3, 6
        sett  r1
        bra   first
byte:   pop   r0
first:  mov   r6, r0
        swap  r6
        xor   r4, r6
        ldi   r2, 8
c1:     shl   r5
        rcl   r4
        bcc   c2
        ldw   r6, 0x8000
        xor   r4, r6
        ldw   r6, 0x6300
        xor   r5, r6
c2:     djnz  r2, c1
        call  send
        dec   r3
        bne   byte
        not   r4
        not   r5
        mov   r0, r4
        swap  r0
        call  send
        mov   r0, r4
        call  send
        mov   r0, r5
        swap  r0
        call  send
        waitd 40
        bra   loop
send:   rev8  r0
        ldih  r0, 0xFF
        shl   r0
        ldi   r2, 10
        waitd 10
        rcr   r0
s1:     wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, s1
        ret
