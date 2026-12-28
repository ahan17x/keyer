; Synthetic speaker: pulse distance code in bursts of a 38 kHz carrier. A
; leader burst of 342 carrier periods and a pause of 171, then for every
; bit a burst of 21 periods and a pause of 21 periods (0) or 64 (1); an
; address byte and a command byte, MSB first; a closing burst; then quiet
; for 1020 periods.
.equ IR, uo3
.equ HALF, 52                   ; half a carrier period at 4 MHz
        ldi   r1, HALF
loop:   pop   r0                ; address
        pop   r3                ; command
        swap  r0
        or    r0, r3
        sett  r1
        ldw   r4, 342
        call  burst
        waitd 255
        waitd 87
        ldi   r2, 16
bit:    ldi   r4, 21
        call  burst
        shl   r0
        bcc   zero
        waitd 86
zero:   waitd 42
        djnz  r2, bit
        ldi   r4, 21
        call  burst
        ldi   r2, 8
quiet:  waitd 255
        djnz  r2, quiet
        bra   loop
burst:  set   IR
        waitd 1
        clr   IR
        waitd 1
        djnz  r4, burst
        ret
