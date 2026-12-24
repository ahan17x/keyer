; Synthetic speaker: asynchronous NRZ (start bit, 8 data bits LSB first,
; stop bit), four data bytes followed by a CRC-32 (the reflected polynomial
; 0xEDB88320, start value 0xFFFFFFFF, the result inverted), low byte first.
.equ TX, uo2
.equ DIV, 625                   ; 19200 baud at 12 MHz
        ldw   r1, DIV
        set   TX
loop:   pop   r0
        ldw   r4, 0xFFFF        ; the CRC: r4 the upper half, r5 the lower
        ldw   r5, 0xFFFF
        ldi   r3, 4
        bra   first
byte:   pop   r0
first:  sett  r1                ; the CRC step takes a time that depends on the data:
        xor   r5, r0            ; the timer hides it
        ldi   r2, 8
c1:     shr   r4
        rcr   r5
        bcc   c2
        ldw   r6, 0xEDB8
        xor   r4, r6
        ldw   r6, 0x8320
        xor   r5, r6
c2:     djnz  r2, c1
        call  send
        djnz  r3, byte
        not   r4
        not   r5
        sett  r1
        mov   r0, r5
        call  send
        sett  r1
        mov   r0, r5
        swap  r0
        call  send
        sett  r1
        mov   r0, r4
        call  send
        sett  r1
        mov   r0, r4
        swap  r0
        call  send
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
