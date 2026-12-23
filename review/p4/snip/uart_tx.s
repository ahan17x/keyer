; isa.md section 5, UART transmit recipe, written as the text describes it
.equ TX, 18
        ldw   r1, 521          ; F / B = 60 MHz / 115200
loop:   pop   r0
        sett  r1               ; "SETT once per byte"
        clc
        wrc   TX               ; start bit
        waitd 1
        ldi   r2, 8
bit:    shr   r0
        wrc   TX               ; "per bit: WRC tx then WAITD 1"
        waitd 1
        djnz  r2, bit
        setc
        wrc   TX               ; stop bit
        waitd 1
        bra   loop
