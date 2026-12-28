; Synthetic speaker (docs/LEARN.md, learner development): four values of
; eleven bits, packed one after the other, least significant bit first,
; into six characters 8N1 (44 bits and four zeros). The host gives each
; value as two bytes: bits 0 to 7, then bits 8 to 10. A value's bits
; therefore lie across two or three characters. 100000 baud at 12 MHz;
; the bit timer is restarted for every character.
.equ TX, uo4
.equ DIV, 120
        ldi   r1, DIV
        set   TX                ; idle high
loop:   ldi   r4, 4             ; four values a message
        ldi   r6, 8             ; bits still missing in the character being filled
val:    pop   r0                ; bits 0 to 7
        pop   r3                ; bits 8 to 10
        swap  r3
        or    r0, r3
        ldi   r2, 11
vbit:   shr   r0                ; the value's next bit
        rcr   r5                ; into the character from the top: its first bit ends up lowest
        djnz  r6, vnext
        call  send              ; eight bits collected
        ldi   r6, 8
vnext:  djnz  r2, vbit
        djnz  r4, val
fill:   clc                     ; the last character has four bits: zeros above them
        rcr   r5
        djnz  r6, fill
        call  send
        bra   loop
send:   mov   r7, r5
        swap  r7                ; the character was collected in bits 15:8
        ldih  r7, 0xFF          ; ones above the data: stop bit and idle
        shl   r7                ; bit 0 = start bit
        ldi   r3, 10
        sett  r1
        waitd 1
        rcr   r7
s1:     wrc   TX
        rcr   r7
        waitd 1
        djnz  r3, s1
        ret
