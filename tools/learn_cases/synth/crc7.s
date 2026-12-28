; Synthetic speaker: a command frame on a clock and a data line, MSB first,
; data changes as the clock falls: a 0, a 1, six command bits, three
; argument bytes, a CRC-7 over all of that (polynomial x^7 + x^3 + 1, start
; value 0) and a closing 1. The line rests high.
.equ CK, uo4
.equ DO, uo5
        ldi   r1, 40            ; half a bit, in cycles
        set   DO
loop:   pop   r0
        andi  r0, 0x3F
        ori   r0, 0x40
        ldi   r4, 0             ; the CRC, in bits 7 to 1
        ldi   r3, 4
        sett  r1
        bra   first
byte:   pop   r0
first:  mov   r5, r0            ; the CRC of the byte: the timer hides the time it takes
        xor   r4, r5
        ldi   r2, 8
c1:     shl   r4
        mov   r6, r4
        swap  r6
        shr   r6                ; the bit that fell out of the low byte
        bcc   c2
        xori  r4, 0x12          ; the polynomial, one place up
c2:     andi  r4, 0xFF
        djnz  r2, c1
        call  send
        djnz  r3, byte
        mov   r0, r4
        ori   r0, 1             ; the closing 1
        call  send
        set   DO
        waitd 12
        bra   loop
send:   rev8  r0
        ldi   r2, 8
        waitd 4
s1:     outr  DO, r0
        shr   r0
        waitd 1
        set   CK
        waitd 1
        clr   CK
        djnz  r2, s1
        ret
