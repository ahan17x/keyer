; Synthetic speaker: a bi-phase code in bursts of a 36 kHz carrier. Every
; bit takes 64 carrier periods: a one is 32 periods of quiet and then a
; burst of 32, a zero the burst first. Two start bits (ones), then five
; address bits and seven command bits, MSB first; then quiet for 2040
; periods.
.equ IR, uo4
.equ HALF, 28                   ; half a carrier period at 2 MHz
        ldi   r1, HALF
loop:   pop   r0                ; address (5 bits)
        pop   r3                ; command (7 bits)
        ori   r0, 0x60          ; the two start bits above the address
        swap  r0
        shl   r3
        or    r0, r3            ; 14 bits, left-aligned after two shifts
        shl   r0
        sett  r1
        ldi   r2, 14
bit:    shl   r0
        bcs   one
        call  burst
        waitd 64
        bra   next
one:    waitd 64
        call  burst
next:   djnz  r2, bit
        ldi   r2, 16
quiet:  waitd 255
        djnz  r2, quiet
        bra   loop
burst:  ldi   r4, 32
b1:     set   IR
        waitd 1
        clr   IR
        waitd 1
        djnz  r4, b1
        ret
