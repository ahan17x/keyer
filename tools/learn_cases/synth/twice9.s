; Synthetic speaker: an asynchronous frame of nine bytes on one wire (start
; bit, 8 bits LSB first, stop bit), said twice with a pause between.
; 20 kbit/s at 12 MHz. Every register is in use: the bit loop is written
; out.
.equ CLK_HZ, 12000000
.equ TX, uo5
        ldw   r1, CLK_HZ / 20000
        set   TX                ; idle high
loop:   pop   r3                ; nine bytes: two to a register, the last alone
        swap  r3
        pop   r0
        or    r3, r0
        pop   r4
        swap  r4
        pop   r0
        or    r4, r0
        pop   r5
        swap  r5
        pop   r0
        or    r5, r0
        pop   r6
        swap  r6
        pop   r0
        or    r6, r0
        pop   r7
        ldi   r2, 2
again:  mov   r0, r3
        swap  r0                ; the first byte of the two in the low half
        call  send
        call  send
        mov   r0, r4
        swap  r0
        call  send
        call  send
        mov   r0, r5
        swap  r0
        call  send
        call  send
        mov   r0, r6
        swap  r0
        call  send
        call  send
        mov   r0, r7
        call  send
        sett  r1
        waitd 12                ; the pause
        addi  r2, -1
        bne   again
        waitd 24
        bra   loop
send:   sett  r1
        clr   TX                ; start bit
        waitd 1
        outr  TX, r0
        shr   r0
        waitd 1
        outr  TX, r0
        shr   r0
        waitd 1
        outr  TX, r0
        shr   r0
        waitd 1
        outr  TX, r0
        shr   r0
        waitd 1
        outr  TX, r0
        shr   r0
        waitd 1
        outr  TX, r0
        shr   r0
        waitd 1
        outr  TX, r0
        shr   r0
        waitd 1
        outr  TX, r0
        shr   r0                ; the other byte of the two is now in the low half
        waitd 1
        set   TX                ; stop bit
        waitd 1
        ret
