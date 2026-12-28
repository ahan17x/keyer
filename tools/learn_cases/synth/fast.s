; Synthetic speaker: NRZ as fast as an unrolled software loop goes, three
; slots (six cycles) a bit: a start bit, 16 data bits LSB first, a stop bit.
.equ TX, uo4
        ldi   r1, 6
        set   TX
loop:   pop   r0
        pop   r3
        swap  r3
        or    r0, r3
        sett  r1
        clr   TX                ; start bit
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        shr   r0
        wrc   TX
        waitd 1
        set   TX                ; stop bit
        waitd 4
        bra   loop
