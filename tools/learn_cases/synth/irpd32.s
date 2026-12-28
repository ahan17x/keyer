; Synthetic speaker: pulse distance code in bursts of a 38 kHz carrier. A
; leader burst of 342 carrier periods and a pause of 171, then for every
; bit a burst of 21 periods and a pause of 21 periods (0) or 64 (1); an
; address byte, its complement, a command byte, its complement, LSB first;
; a closing burst; then quiet for 1530 periods.
.equ IR, uo5
.equ HALF, 13                   ; half a carrier period at 1 MHz
        ldi   r1, HALF
loop:   pop   r0                ; address
        pop   r3                ; command
        mov   r5, r0
        xori  r5, 0xFF
        swap  r5
        or    r0, r5
        mov   r5, r3
        xori  r5, 0xFF
        swap  r5
        or    r3, r5
        sett  r1
        ldw   r4, 342
        call  burst
        waitd 255
        waitd 87
        ldi   r5, 2
half:   ldi   r2, 16
bit:    ldi   r4, 21
        call  burst
        shr   r0
        bcc   zero
        waitd 86
zero:   waitd 42
        djnz  r2, bit
        mov   r0, r3
        djnz  r5, half
        ldi   r4, 21
        call  burst
        ldi   r2, 12
quiet:  waitd 255
        djnz  r2, quiet
        bra   loop
burst:  set   IR
        waitd 1
        clr   IR
        waitd 1
        djnz  r4, burst
        ret
