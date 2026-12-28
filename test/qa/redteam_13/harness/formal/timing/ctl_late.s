        ldi   r5, 4
        sett  r5
loop:   waitd 1
        nop
        jmp   loop
