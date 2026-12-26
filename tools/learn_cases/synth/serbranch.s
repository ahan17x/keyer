; Synthetic speaker (docs/LEARN.md, learner development): asynchronous
; serial 8E1, four characters a message. The parity of each character is
; counted before it is sent, with a branch that takes one slot more for
; every one in the byte: the time between two characters depends on the
; data, by up to 16 cycles a character, and adds up along the message.
; 115200 baud at 12 MHz; the bit timer is restarted for every character.
.equ CLK_HZ, 12000000
.equ BAUD, 115200
.equ DIV, (CLK_HZ + BAUD / 2) / BAUD
.equ TX, uo7
        ldi   r1, DIV
        set   TX                ; idle high
loop:   pop   r0
        mov   r5, r0
        ldi   r3, 0xFE          ; parity in bit 0, ones above it: stop bit and idle
        ldi   r2, 8
par:    shr   r5
        bcc   par1
        xori  r3, 1             ; a one: one slot more
par1:   djnz  r2, par
        swap  r3
        or    r0, r3
        shl   r0                ; bit 0 = start bit, 8:1 data, 9 parity, 10 stop
        ldi   r2, 11
        sett  r1
        waitd 1
        rcr   r0
bit:    wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, bit
        bra   loop
