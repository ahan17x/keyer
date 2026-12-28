; Synthetic speaker: two data lines to a clock. Select low, then for each
; of three bytes four clock pulses, each carrying two bits: the higher on
; D1, the lower on D0, most significant pair first; select high.
.equ CS, uo2
.equ CK, uo3
.equ D0, uo4
.equ D1, uo5
        set   CS
loop:   pop   r0
        swap  r0
        clr   CS
        ldi   r4, 3
byte:   ldi   r2, 4
pair:   shl   r0
        wrc   D1
        shl   r0
        wrc   D0
        set   CK
        delay 2
        clr   CK
        djnz  r2, pair
        djnz  r4, next
        clr   D0
        clr   D1
        set   CS
        delay 30
        bra   loop
next:   pop   r0
        swap  r0
        bra   byte
