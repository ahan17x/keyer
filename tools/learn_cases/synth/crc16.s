; Synthetic speaker: asynchronous NRZ (start bit, 8 data bits LSB first,
; stop bit), four data bytes followed by a CRC-16 (polynomial x^16 + x^12 +
; x^5 + 1, start value 0xFFFF, bytes taken MSB first), high byte first.
.equ TX, uo2
.equ DIV, 240                   ; 250000 baud at 60 MHz
        ldi   r1, DIV
        ldw   r6, 0x1021
        set   TX
loop:   pop   r0
        ldw   r4, 0xFFFF
        ldi   r3, 4
        bra   first
byte:   pop   r0
first:  sett  r1                ; the CRC step takes a time that depends on the data:
        mov   r7, r0            ; the timer hides it
        call  crcbyte
        mov   r0, r7
        call  send
        djnz  r3, byte
        sett  r1
        mov   r0, r4
        swap  r0
        call  send              ; high byte
        sett  r1
        mov   r0, r4
        call  send              ; low byte
        bra   loop
send:   ldih  r0, 0xFF
        shl   r0
        ldi   r2, 10
        waitd 1
        rcr   r0
s1:     wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, s1
        ret
crcbyte:
        swap  r0
        xor   r4, r0
        ldi   r5, 8
c1:     shl   r4
        bcc   c2
        xor   r4, r6
c2:     djnz  r5, c1
        ret
