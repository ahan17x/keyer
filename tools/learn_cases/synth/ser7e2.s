; Synthetic speaker (docs/LEARN.md, learner development): asynchronous
; serial, 7 data bits LSB first, even parity, two stop bits (7E2), three
; characters a message back to back. 38400 baud at 12 MHz is 312.5 cycles
; a bit: the rate is no divisor of the clock, the timer runs at 313. The
; bit timer is started once a message and runs through its characters.
.equ CLK_HZ, 12000000
.equ BAUD, 38400
.equ DIV, (CLK_HZ + BAUD / 2) / BAUD
.equ TX, uo3
        ldw   r1, DIV
        set   TX                ; idle high
loop:   pop   r0                ; the first character of a message
        sett  r1
        ldi   r4, 3
        bra   first
char:   pop   r0
first:  ldi   r3, 0             ; parity
        ldi   r2, 7
        waitd 1
        clr   TX                ; start bit
bit:    xor   r3, r0            ; bit 0 collects the parity
        shr   r0
        waitd 1
        wrc   TX
        djnz  r2, bit
        waitd 1
        outr  TX, r3            ; even parity
        waitd 1
        set   TX                ; two stop bits
        waitd 1
        djnz  r4, char
        waitd 1
        bra   loop
