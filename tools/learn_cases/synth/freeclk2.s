; Synthetic speaker: a clock that never stops (the second thread) and
; one-byte frames in step with it: enable high on a falling clock edge, 8
; bits MSB first, each put out on a falling edge, then two more clock
; periods with the data line low before enable falls. The first thread
; finds the edges by watching the clock pin.
.equ SCK, uo2
.equ EN, uo3
.equ DAT, uo4
        start
        rds   r7
        andi  r7, 0x40
        bne   clock
loop:   pop   r0
        swap  r0
        ldi   r2, 8
        wtf   SCK
        set   EN
bit:    wtf   SCK
        shl   r0
        wrc   DAT
        djnz  r2, bit
        wtf   SCK
        clr   DAT
        wtf   SCK
        wtf   SCK
        clr   EN
        bra   loop
clock:  set   SCK
        delay 5
        clr   SCK
        delay 3
        bra   clock
