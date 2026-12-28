; Synthetic speaker: pulse width code, LSB first: a high pulse of one unit
; is a 0, of three units a 1, with one unit low after it. A sync pulse of
; twelve units, five half bytes of data (the low half of byte 0, then bytes
; 1 and 2, low half first) and a half byte that is the sum of the five,
; modulo 16.
.equ TX, uo4
.equ UNIT, 400
        ldw   r1, UNIT
loop:   pop   r3
        andi  r3, 15
        pop   r4
        pop   r5
        mov   r6, r3            ; the sum of the half bytes
        mov   r0, r4
        andi  r0, 15
        add   r6, r0
        mov   r0, r4
        shr   r0
        shr   r0
        shr   r0
        shr   r0
        add   r6, r0
        mov   r0, r5
        andi  r0, 15
        add   r6, r0
        mov   r0, r5
        shr   r0
        shr   r0
        shr   r0
        shr   r0
        add   r6, r0
        sett  r1
        set   TX
        waitd 12
        clr   TX
        waitd 2
        mov   r0, r3
        ldi   r2, 4
        call  send
        mov   r0, r4
        ldi   r2, 8
        call  send
        mov   r0, r5
        ldi   r2, 8
        call  send
        mov   r0, r6
        ldi   r2, 4
        call  send
        waitd 20
        bra   loop
send:   set   TX
        shr   r0
        bcc   z
        waitd 2
z:      waitd 1
        clr   TX
        waitd 1
        djnz  r2, send
        ret
