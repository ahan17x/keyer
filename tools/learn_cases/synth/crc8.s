; Synthetic speaker: clock and data, three bytes MSB first followed by a
; CRC-8 (polynomial x^8 + x^2 + x + 1, start value 0) of the three.
.equ SCK, uo3
.equ SDA, uo4
        ldi   r1, 60            ; half a clock period, in cycles
loop:   pop   r0
        ldi   r4, 0             ; CRC
        ldi   r3, 3
        bra   first
byte:   pop   r0
first:  sett  r1                ; the CRC step takes a time that depends on the data:
        mov   r7, r0            ; the timer hides it
        call  crcbyte
        mov   r0, r7
        waitd 3
        call  send
        djnz  r3, byte
        mov   r0, r4
        call  send
        clr   SDA
        waitd 6
        bra   loop
send:   swap  r0
        ldi   r2, 8
s1:     shl   r0
        wrc   SDA
        waitd 1
        set   SCK
        waitd 1
        clr   SCK
        djnz  r2, s1
        ret
crcbyte:
        xor   r4, r0
        ldi   r5, 8
c1:     shl   r4
        mov   r6, r4
        swap  r6
        shr   r6                ; C = the bit shifted out of the low byte
        bcc   c2
        xori  r4, 0x07
c2:     andi  r4, 0xFF
        djnz  r5, c1
        ret
