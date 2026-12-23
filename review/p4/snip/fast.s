; isa.md section 5: "Fastest software bit rate per thread is one bit every two slots (WRC + WAITD 1)"
        ldi   r1, 4            ; period 4 cycles = F/4
        sett  r1
bit:    shr   r0
        wrc   18
        waitd 1
        djnz  r2, bit
        halt
