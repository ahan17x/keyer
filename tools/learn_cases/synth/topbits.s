; Synthetic speaker: one wire, a start bit, the top two bits of the first
; message byte (bit 6 first), the eight bits of the second (LSB first), a
; stop bit. 20 kbit/s at 12 MHz.
.equ CLK_HZ, 12000000
.equ TX, uo5
        ldw   r1, CLK_HZ / 20000
        set   TX                ; idle high
loop:   pop   r0
        pop   r3
        ldi   r2, 6
down:   shr   r0                ; bit 6 to the bottom
        djnz  r2, down
        sett  r1
        clr   TX                ; start bit
        waitd 1
        ldi   r2, 2
top:    outr  TX, r0
        shr   r0
        waitd 1
        djnz  r2, top
        ldi   r2, 8
low:    outr  TX, r3
        shr   r3
        waitd 1
        djnz  r2, low
        set   TX                ; stop bit
        waitd 3
        bra   loop
