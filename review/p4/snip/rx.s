; isa.md section 5: UART receive recipe
.equ RX, 11
        ldw   r1, 781          ; 1.5 bit periods
        ldw   r3, 521
        wtf   RX
        sett  r1
        waitd 1
        sett  r3
        ldi   r2, 8
bit:    rdc   RX
        rcr   r0
        waitd 1
        djnz  r2, bit
        halt
