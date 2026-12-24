; Synthetic speaker (docs/LEARN.md, learner development): asynchronous NRZ,
; one start bit, 8 data bits LSB first, even parity, one stop bit.
; The bit timer is restarted for every byte.
.equ CLK_HZ, 12000000
.equ BAUD, 38400
.equ DIV, (CLK_HZ + BAUD / 2) / BAUD        ; 313 at 12 MHz: an odd period
.equ TX, uo5
        ldw   r1, DIV
        set   TX                ; idle high
loop:   pop   r0
        ldi   r3, 0             ; parity
        ldi   r2, 8
        sett  r1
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
        set   TX                ; stop bit
        waitd 1
        bra   loop
