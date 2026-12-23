; isa.md section 5: Timeout recipe
        ldw   r1, 60000
        sett  r1
        setd  25
        wt1t  2
        bcs   handler
        halt
handler: halt
