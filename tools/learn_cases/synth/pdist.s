; Synthetic speaker: pulse distance code on a line that idles high. A long
; low leader and a pause, then for every bit a low pulse of one unit and a
; pause of one unit (0) or three (1). Address byte, data byte, the data
; byte inverted, LSB first; a closing pulse.
.equ TX, uo7
.equ T, 600                     ; the unit, in cycles
        ldw   r1, T
        set   TX
loop:   pop   r0                ; address
        pop   r3                ; data
        mov   r4, r3
        xori  r4, 0xFF          ; data inverted
        sett  r1
        clr   TX
        waitd 16
        set   TX
        waitd 8
        call  send
        mov   r0, r3
        call  send
        mov   r0, r4
        call  send
        clr   TX                ; closing pulse
        waitd 1
        set   TX
        waitd 40
        bra   loop
send:   ldi   r2, 8
sb:     clr   TX
        waitd 1
        set   TX
        shr   r0
        bcc   zero
        waitd 2
zero:   waitd 1
        djnz  r2, sb
        ret
