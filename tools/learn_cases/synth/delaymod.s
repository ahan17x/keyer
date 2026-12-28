; Synthetic speaker: delay modulation. A one changes the line in the
; middle of its bit; a zero does not, and a zero that follows a zero
; changes the line at the start of its bit. 16 data bits MSB first after
; a start bit that is a one. The line goes back low after the frame.
.equ TX, uo4
.equ HALF, 200                  ; half a bit, in cycles
        ldi   r1, HALF
        ldi   r5, 0             ; the line's level
loop:   pop   r0
        swap  r0
        pop   r3
        or    r0, r3
        sett  r1
        waitd 1                 ; the start bit: a one
        xori  r5, 1
        outr  TX, r5
        waitd 1
        ldi   r4, 1             ; the bit before
        ldi   r2, 16
bit:    shl   r0
        bcs   one
        cmpi  r4, 0
        bne   quiet
        xori  r5, 1             ; zero after zero: change now
        outr  TX, r5
quiet:  ldi   r4, 0
        waitd 2
        bra   next
one:    waitd 1
        xori  r5, 1
        outr  TX, r5
        ldi   r4, 1
        waitd 1
next:   djnz  r2, bit
        waitd 3
        clr   TX                ; idle low
        ldi   r5, 0
        waitd 10
        bra   loop
