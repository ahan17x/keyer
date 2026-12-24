; Synthetic speaker: clock and data, no select. The clock runs for eight
; cycles with the data line high before a frame, then a start bit (0), 16
; data bits MSB first, a stop bit (1), and four more clock cycles. Data
; changes on the falling edge. Between frames the clock rests low.
.equ SCK, uio0
.equ DAT, uio1
        ldi   r1, 20            ; half a clock period, in cycles
        ldi   r5, 0x02          ; clock low, data high
        outb  r5
        oen   SCK
        oen   DAT
loop:   pop   r0
        swap  r0
        pop   r3
        or    r0, r3
        sett  r1
        ldi   r2, 8
        call  clocks
        clr   DAT               ; start bit
        call  pulse
        ldi   r2, 16
bit:    shl   r0
        wrc   DAT
        call  pulse
        djnz  r2, bit
        set   DAT               ; stop bit
        ldi   r2, 5
        call  clocks
        waitd 20
        bra   loop
clocks: rdlr  r6
ck:     call  pulse
        djnz  r2, ck
        jmpr  r6
pulse:  waitd 1
        set   SCK
        waitd 1
        clr   SCK
        ret
