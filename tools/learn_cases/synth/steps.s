; Synthetic speaker: a motor driver's step and direction lines. A message
; is two moves; each move is three bytes: the direction (bit 0 of the
; first), the number of steps (the second, 1 to 12) and the step period
; in units of 50 us (the third, at least 4). The direction line is set,
; then every step is a high pulse of 100 us on the step line, one period
; after the one before.
.equ STEP, uo4
.equ DIR, uo5
.equ T, 100                     ; 50 us at 2 MHz
        ldi   r1, T
loop:   ldi   r5, 2
move:   pop   r0                ; direction
        pop   r2                ; steps
        pop   r3                ; period
        outr  DIR, r0
        sett  r1
step:   mov   r4, r3
        addi  r4, -2
        set   STEP
        waitd 2
        clr   STEP
gap:    waitd 1
        djnz  r4, gap
        djnz  r2, step
        djnz  r5, move
        bra   loop
