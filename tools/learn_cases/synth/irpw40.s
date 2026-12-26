; Synthetic speaker: pulse width code in bursts of a 40 kHz carrier. A
; leader burst of 96 carrier periods and a pause of 24, then for every bit
; a burst of 36 periods (0) or 72 (1) and a pause of 24; four bytes, LSB
; first; then quiet for 1020 periods. Long messages do not fit the capture
; memory.
.equ IR, uo2
.equ HALF, 25                   ; half a carrier period at 2 MHz
        ldi   r1, HALF
loop:   pop   r0
        ldi   r3, 4
        sett  r1
        ldi   r4, 96
        call  burst
        waitd 48
        bra   first
byte:   pop   r0
first:  ldi   r2, 8
bit:    ldi   r4, 36
        shr   r0
        bcc   zero
        ldi   r4, 72
zero:   call  burst
        waitd 48
        djnz  r2, bit
        djnz  r3, byte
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
