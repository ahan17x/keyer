; Synthetic speaker: pulse counts that carry a number (loop dialling). The
; line idles high. Each of three digits (1 to 10) is sent as that many low
; pulses of 6 ms, 4 ms apart; 30 ms of rest after a digit; 60 more after
; the last.
.equ LINE, uo6
.equ MS, 250                    ; 1 ms at 250 kHz
        ldi   r1, MS
        set   LINE
loop:   ldi   r3, 3
        pop   r0
        sett  r1
        bra   first
digit:  pop   r0
first:  clr   LINE
        waitd 6
        set   LINE
        waitd 4
        djnz  r0, first
        waitd 26
        djnz  r3, digit
        waitd 60
        bra   loop
