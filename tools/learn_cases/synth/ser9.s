; Synthetic speaker (docs/LEARN.md, learner development): asynchronous
; serial with nine data bits LSB first, no parity, one stop bit (9N1), two
; characters a message. The host gives each character as two bytes: the
; low eight bits, then the ninth (an address mark). 250000 baud at 60 MHz.
.equ CLK_HZ, 60000000
.equ BAUD, 250000
.equ DIV, (CLK_HZ + BAUD / 2) / BAUD
.equ TX, uo2
        ldw   r1, DIV
        set   TX                ; idle high
loop:   pop   r0                ; bits 0 to 7
        pop   r3                ; bit 8
        ori   r3, 0xFE          ; ones above the data: stop bit and idle
        swap  r3
        or    r0, r3
        shl   r0                ; bit 0 = start bit, bits 9:1 = data, bit 10 = stop
        ldi   r2, 11
        sett  r1
        waitd 1
        rcr   r0
bit:    wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, bit
        bra   loop
