; Synthetic speaker: a clock, a mode line and a data line. Once, after
; reset: five clock pulses with the mode line high, then one with it low.
; For every message of two bytes: three pulses with the mode line 1, 0, 0;
; 16 data bits LSB first, the mode line high during the last; then two
; pulses with the mode line 1 and 0. Lines change after the falling clock
; edge.
.equ TCK, uo2
.equ TMS, uo3
.equ TDI, uo4
        ldi   r1, 20            ; half a clock period, in cycles
        sett  r1
        set   TMS
        ldi   r2, 5
rst:    call  pulse
        djnz  r2, rst
        clr   TMS
        call  pulse
loop:   pop   r0
        pop   r3
        swap  r3
        or    r0, r3
        sett  r1
        set   TMS
        call  pulse
        clr   TMS
        call  pulse
        call  pulse
        ldi   r2, 15
bit:    shr   r0
        wrc   TDI
        call  pulse
        djnz  r2, bit
        shr   r0
        wrc   TDI
        set   TMS
        call  pulse
        call  pulse
        clr   TMS
        clr   TDI
        call  pulse
        waitd 4
        bra   loop
pulse:  waitd 1
        set   TCK
        waitd 1
        clr   TCK
        ret
