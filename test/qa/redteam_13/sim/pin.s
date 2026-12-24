; thread 0 toggles output pin 18 (uo[2]) every few slots
loop:   set   18
        nop
        clr   18
        jmp   loop
