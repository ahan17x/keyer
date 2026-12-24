; Synthetic speaker (docs/LEARN.md, learner development): asynchronous
; serial on an inverted line: idle low, a high start bit, eight data bits
; LSB first sent upside down, even parity (upside down too), two low stop
; bits. Five characters a message, 100000 baud at 12 MHz.
.equ CLK_HZ, 12000000
.equ BAUD, 100000
.equ DIV, (CLK_HZ + BAUD / 2) / BAUD
.equ TX, uo6
        ldw   r1, DIV
        clr   TX                ; idle low
loop:   ldi   r4, 5
char:   pop   r0
        ldi   r5, 1             ; parity, upside down
        not   r0                ; the line is inverted
        ldi   r2, 8
        sett  r1
        set   TX                ; start bit
        waitd 1
bit:    outr  TX, r0
        xor   r5, r0
        shr   r0
        waitd 1
        djnz  r2, bit
        outr  TX, r5
        waitd 1
        clr   TX                ; two stop bits
        waitd 2
        dec   r4
        bne   char
        bra   loop
