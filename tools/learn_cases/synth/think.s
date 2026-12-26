; Synthetic speaker: clock and data. Once, after reset: eight clock pulses
; with the data line high. Then, for every message of two bytes, the
; device works out a CRC-8 (polynomial 0x07) in a loop that takes one slot
; more for every step that folds the polynomial in, so the frame begins a
; little sooner or later from message to message; then a start bit (0),
; the 16 data bits MSB first, the 8 CRC bits and a stop bit (1), the data
; line changing after the falling clock edge.
.equ SCK, uo2
.equ DAT, uo3
        ldi   r1, 30            ; half a clock period, in cycles
        set   DAT
        sett  r1
        ldi   r2, 8
pre:    call  pulse
        djnz  r2, pre
        ldw   r6, 0x0700        ; the polynomial, at the high byte
loop:   pop   r0
        pop   r3
        ldi   r5, 0             ; the CRC, kept in the high byte
        mov   r7, r0
        swap  r7
        xor   r5, r7
        ldi   r2, 8
c1:     shl   r5
        bcc   c2
        xor   r5, r6
c2:     djnz  r2, c1
        mov   r7, r3
        swap  r7
        xor   r5, r7
        ldi   r2, 8
c3:     shl   r5
        bcc   c4
        xor   r5, r6
c4:     djnz  r2, c3
        sett  r1
        clr   DAT               ; start bit
        call  pulse
        mov   r4, r0
        swap  r4
        or    r4, r3
        ldi   r2, 16
b1:     shl   r4
        wrc   DAT
        call  pulse
        djnz  r2, b1
        mov   r4, r5
        ldi   r2, 8
b2:     shl   r4
        wrc   DAT
        call  pulse
        djnz  r2, b2
        set   DAT               ; stop bit
        call  pulse
        waitd 6
        bra   loop
pulse:  waitd 1
        set   SCK
        waitd 1
        clr   SCK
        ret
