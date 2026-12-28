; Synthetic speaker: a clocked serial frame of 15 bytes, each byte with its
; own chip select pulse, MSB first, data set up before the rising clock
; edge. 1 MHz at 60 MHz.
.equ CS, uo2
.equ SCK, uo3
.equ MOSI, uo4
        ldi   r1, 30            ; half a clock period, in cycles
        set   CS
loop:   ldi   r4, 15
byte:   pop   r0
        swap  r0                ; the byte to the high half: shl gives its MSB
        ldi   r2, 8
        sett  r1
        clr   CS
bit:    shl   r0
        wrc   MOSI
        waitd 1
        set   SCK
        waitd 1
        clr   SCK
        djnz  r2, bit
        clr   MOSI
        waitd 1
        set   CS
        waitd 3
        addi  r4, -1
        bne   byte
        waitd 40
        bra   loop
