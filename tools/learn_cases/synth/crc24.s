; Synthetic speaker: select low, five bytes MSB first on a clock (data
; changes as the clock falls), then a CRC-24 of them (polynomial 0x864CFB,
; start value 0xB704CE, no final XOR), high byte first, select high. The
; clock rests for four bit times before every byte: the CRC of the byte is
; worked out there, and the timer hides how long that takes.
.equ CS, uio0
.equ CK, uio1
.equ DO, uio2
.equ HALF, 30                   ; half a bit, in cycles
        od    CS
        od    CK
        od    DO
        clr   CK
        ldi   r1, HALF
loop:   pop   r0
        ldw   r4, 0xB704        ; the CRC, kept left-aligned in r4:r5
        ldw   r5, 0xCE00
        ldi   r3, 5
        sett  r1
        clr   CS
        bra   first
byte:   pop   r0
first:  mov   r6, r0
        swap  r6
        xor   r4, r6
        ldi   r2, 8
c1:     shl   r5
        rcl   r4
        bcc   c2
        ldw   r6, 0x864C
        xor   r4, r6
        ldw   r6, 0xFB00
        xor   r5, r6
c2:     djnz  r2, c1
        call  send
        dec   r3
        bne   byte
        mov   r0, r4
        swap  r0
        call  send
        mov   r0, r4
        call  send
        mov   r0, r5
        swap  r0
        call  send
        waitd 2
        set   CS
        waitd 8
        bra   loop
send:   rev8  r0
        ldi   r2, 8
        waitd 8
s1:     outr  DO, r0
        shr   r0
        waitd 1
        set   CK
        waitd 1
        clr   CK
        djnz  r2, s1
        ret
