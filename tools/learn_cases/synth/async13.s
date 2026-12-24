; Synthetic speaker: an asynchronous frame of 13 bytes on one wire, start
; bit, 8 bits LSB first, stop bit; seven message bytes with a different
; fixed separator byte between each two. 24000 baud at 12 MHz.
.equ CLK_HZ, 12000000
.equ DIV, CLK_HZ / 24000        ; 500 cycles a bit
.equ TX, uo5
        ldw   r1, DIV
        set   TX                ; idle high
loop:   pop   r0
        call  send
        ldi   r0, 0x2C
        call  send
        pop   r0
        call  send
        ldi   r0, 0x3B
        call  send
        pop   r0
        call  send
        ldi   r0, 0x7C
        call  send
        pop   r0
        call  send
        ldi   r0, 0x2F
        call  send
        pop   r0
        call  send
        ldi   r0, 0x5E
        call  send
        pop   r0
        call  send
        ldi   r0, 0x40
        call  send
        pop   r0
        call  send
        sett  r1
        waitd 30                ; the line rests between frames
        bra   loop
send:   ldi   r2, 8
        sett  r1
        clr   TX                ; start bit
bit:    waitd 1
        outr  TX, r0
        shr   r0
        djnz  r2, bit
        waitd 1
        set   TX                ; stop bit
        waitd 1
        ret
