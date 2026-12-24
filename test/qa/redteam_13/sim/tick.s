; thread 0: timer period 4 cycles, toggle pin 18 on every tick
        ldi   r0, 4
        sett  r0
loop:   waitd 1
        set   18
        waitd 1
        clr   18
        jmp   loop
