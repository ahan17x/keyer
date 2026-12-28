; Synthetic speaker (docs/LEARN.md, learner development): a frame of six
; characters, each a start bit, eight data bits LSB first and two stop
; bits, after a long break (the line low for 25 bit times) and a mark of
; three bit times. 250000 baud at 12 MHz.
.equ CLK_HZ, 12000000
.equ BAUD, 250000
.equ DIV, (CLK_HZ + BAUD / 2) / BAUD
.equ TX, uo4
        ldi   r1, DIV
        set   TX                ; idle high
loop:   pop   r0                ; wait for a message
        sett  r1
        clr   TX                ; break
        waitd 25
        set   TX                ; mark after break: three bit times with the wait below
        waitd 2
        ldi   r4, 6
        bra   first
char:   pop   r0
first:  ldih  r0, 0xFF          ; ones above the data: the stop bits
        shl   r0                ; bit 0 = start bit
        ldi   r2, 10            ; start, 8 data, the first stop bit
        rcr   r0
        waitd 1                 ; the second stop bit of the character before
bit:    wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, bit
        djnz  r4, char
        waitd 1
        bra   loop
