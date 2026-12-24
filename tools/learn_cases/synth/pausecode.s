; Synthetic speaker: a pause code. The line is high; a short low pause
; marks a bit. A one has its pause in the middle of the bit; a zero after
; a zero has it at the start; a zero after a one has none. A start mark
; (a pause at the start of a bit), then 8 bits LSB first for each of two
; bytes, each byte followed by an odd parity bit, then an end: a zero
; coded by the same rule and a quiet bit.
.equ TX, uo3
.equ HALF, 240                  ; half a bit, in cycles
.equ PW, 59                     ; a pause lasts 2 * (PW + 1) cycles
        set   TX
        ldi   r1, HALF
loop:   pop   r0
        sett  r1
        clr   TX                ; start mark
        delay PW
        set   TX
        waitd 2
        ldi   r4, 0             ; the bit before (the start counts as a zero)
        ldi   r3, 2
byte:   ldi   r5, 1             ; parity, odd
        ldi   r2, 8
bit:    shr   r0
        bcs   one
        call  zero
        bra   next
one:    call  mark
        xori  r5, 1
next:   djnz  r2, bit
        shr   r5                ; the parity bit, by the same rule
        bcs   pone
        call  zero
        bra   pdone
pone:   call  mark
pdone:  dec   r3
        beq   end
        pop   r0
        bra   byte
end:    call  zero              ; the end: a zero and nothing
        waitd 12
        bra   loop

zero:   cmpi  r4, 0
        bne   zq
        clr   TX
        delay PW
        set   TX
zq:     ldi   r4, 0
        waitd 2
        ret
mark:   waitd 1
        clr   TX
        delay PW
        set   TX
        ldi   r4, 1
        waitd 1
        ret
