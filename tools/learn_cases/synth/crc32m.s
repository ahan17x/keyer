; Synthetic speaker: Manchester code (a one is low then high), eight
; preamble ones and a zero, then three data bytes MSB first and a CRC-32 of
; them (polynomial 0x04C11DB7, start value 0xFFFFFFFF, no final XOR), high
; byte first. The CRC is worked out before the frame starts.
.equ TX, uo6
.equ HALF, 300                  ; half a bit, in cycles
        ldw   r1, HALF
loop:   pop   r0
        swap  r0
        pop   r3
        or    r0, r3            ; r0: bytes 0 and 1
        pop   r3
        swap  r3                ; r3: byte 2, in the upper half
        sett  r1                ; the CRC takes a time that depends on the data: the timer hides it
        ldw   r4, 0xFFFF        ; the CRC: r4 the upper half, r5 the lower
        ldw   r5, 0xFFFF
        xor   r4, r0
        ldi   r2, 16
        call  crc
        xor   r4, r3
        ldi   r2, 8
        call  crc
        waitd 2
        ldi   r2, 8
pre:    clr   TX
        waitd 1
        set   TX
        waitd 1
        djnz  r2, pre
        set   TX                ; a zero
        waitd 1
        clr   TX
        waitd 1
        ldi   r2, 16
        call  send
        mov   r0, r3
        ldi   r2, 8
        call  send
        mov   r0, r4
        ldi   r2, 16
        call  send
        mov   r0, r5
        ldi   r2, 16
        call  send
        clr   TX                ; idle low
        waitd 8
        bra   loop
send:   shl   r0
        bcs   one
        set   TX
        waitd 1
        clr   TX
        bra   next
one:    clr   TX
        waitd 1
        set   TX
next:   waitd 1
        djnz  r2, send
        ret
crc:    shl   r5
        rcl   r4
        bcc   c2
        ldw   r6, 0x04C1
        xor   r4, r6
        ldw   r6, 0x1DB7
        xor   r5, r6
c2:     djnz  r2, crc
        ret
