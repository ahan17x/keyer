; Synthetic speaker: clocked serial frame, chip select low for 16 bits,
; MSB first, data set up before the rising clock edge. 1 MHz at 60 MHz.
.equ CS, uo2
.equ SCK, uo3
.equ MOSI, uo4
        ldi   r1, 30            ; half a clock period, in cycles
        set   CS
loop:   pop   r0
        swap  r0                ; first byte is the high half
        pop   r3
        or    r0, r3
        ldi   r2, 16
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
        waitd 2
        bra   loop
