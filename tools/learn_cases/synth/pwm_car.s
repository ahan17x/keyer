; Synthetic speaker: pulse width code in bursts of a 40 kHz carrier. A
; leader burst of 96 carrier periods and a pause of 24, then for every bit
; a burst of 24 periods (0) or 48 (1) and a pause of 24; 12 bits LSB first
; (a byte and the low four bits of a second).
.equ IR, uo5
.equ HALF, 150                  ; half a carrier period at 12 MHz
        ldi   r1, HALF
loop:   pop   r0
        pop   r3
        andi  r3, 0x0F
        swap  r3
        or    r0, r3
        sett  r1
        ldi   r4, 96
        call  burst
        waitd 48
        ldi   r2, 12
bit:    ldi   r4, 24
        shr   r0
        bcc   zero
        ldi   r4, 48
zero:   call  burst
        waitd 48
        djnz  r2, bit
        waitd 255
        waitd 255
        bra   loop
burst:  set   IR
        waitd 1
        clr   IR
        waitd 1
        djnz  r4, burst
        ret
