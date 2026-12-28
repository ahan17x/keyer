; Synthetic speaker: lengths that carry a number. A frame of three
; channels: for each a high pulse of 300 us and then low for 700 us plus
; 4 us for every unit of the channel's byte; a closing pulse; then low for
; at least 4 ms.
.equ OUT, uo4
.equ TICK, 48                   ; 4 us at 12 MHz
        ldi   r1, TICK
loop:   pop   r0
        ldi   r3, 3
        sett  r1
        bra   first
chan:   pop   r0
first:  set   OUT
        waitd 75
        clr   OUT
        addi  r0, 100
        addi  r0, 75            ; 175 ticks and one for every unit
wait:   waitd 1
        djnz  r0, wait
        djnz  r3, chan
        set   OUT
        waitd 75
        clr   OUT
        ldi   r2, 4
quiet:  waitd 250
        djnz  r2, quiet
        bra   loop
