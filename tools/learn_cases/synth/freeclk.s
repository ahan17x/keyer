; Synthetic speaker: a clock that never stops (the second thread), and
; frames in step with it: select low on a falling clock edge, 16 bits LSB
; first, each put out on a falling edge, select high. The first thread
; finds the edges by watching the clock pin.
.equ SCK, uo2
.equ SEL, uo3
.equ DAT, uo4
        start
        rds   r7
        andi  r7, 0x40
        bne   clock
        set   SEL
loop:   pop   r0
        pop   r3
        swap  r3
        or    r0, r3            ; second byte is the high half
        ldi   r2, 16
        wtf   SCK
        clr   SEL
bit:    wtf   SCK
        shr   r0
        wrc   DAT
        djnz  r2, bit
        wtf   SCK
        clr   DAT
        set   SEL
        bra   loop
clock:  set   SCK
        delay 9
        clr   SCK
        delay 8
        bra   clock
