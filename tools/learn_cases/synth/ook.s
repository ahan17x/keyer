; Synthetic speaker: bursts of a 38 kHz carrier. A leader burst and a
; pause, then for every bit a burst of 8 carrier periods and a pause of 8
; periods (0) or 24 (1); one byte and its complement, LSB first; a closing
; burst.
.equ IR, uo2
.equ HALF, 158                  ; half a carrier period at 12 MHz
        ldi   r1, HALF
loop:   pop   r0
        mov   r3, r0
        xori  r3, 0xFF
        swap  r3
        or    r0, r3
        sett  r1
        ldi   r4, 32
        call  burst
        waitd 32
        ldi   r2, 16
bit:    ldi   r4, 8
        call  burst
        shr   r0
        bcc   zero
        waitd 32
zero:   waitd 16
        djnz  r2, bit
        ldi   r4, 8
        call  burst
        waitd 200
        bra   loop
burst:  set   IR
        waitd 1
        clr   IR
        waitd 1
        djnz  r4, burst
        ret
