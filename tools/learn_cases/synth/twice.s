; Synthetic speaker: a clocked serial frame of four bytes, sent twice with
; a pause between (a device that repeats what it says). MSB first, 500 kHz
; at 12 MHz.
.equ CS, uo2
.equ SCK, uo3
.equ MOSI, uo4
        ldi   r1, 12            ; half a clock period, in cycles
        set   CS
loop:   pop   r4
        swap  r4
        pop   r0
        or    r4, r0            ; bytes 0 and 1
        pop   r5
        swap  r5
        pop   r0
        or    r5, r0            ; bytes 2 and 3
        ldi   r3, 2
again:  sett  r1
        clr   CS
        mov   r0, r4
        call  send
        mov   r0, r5
        call  send
        waitd 1
        set   CS
        waitd 12
        djnz  r3, again
        waitd 20
        bra   loop
send:   ldi   r2, 16
bit:    shl   r0
        wrc   MOSI
        waitd 1
        set   SCK
        waitd 1
        clr   SCK
        djnz  r2, bit
        ret
