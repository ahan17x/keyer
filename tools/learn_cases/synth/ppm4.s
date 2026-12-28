; Synthetic speaker: symbols of four lengths, two message bits each. The
; line idles high. A start pulse, then for every pair of bits, low pair
; first, a low pulse of 2 units and a pause that is looked up: 4 units for
; 00, 6 for 01, 9 for 10, 13 for 11; two bytes, eight symbols; a closing
; pulse.
.equ TX, uo3
.equ T, 120                     ; the unit: 10 us at 12 MHz
        ldi   r1, T
        set   TX
loop:   pop   r0
        ldi   r3, 2
        sett  r1
        clr   TX                ; start pulse
        waitd 8
        set   TX
        waitd 8
        bra   first
byte:   pop   r0
first:  ldi   r2, 4
sym:    mov   r4, r0
        andi  r4, 3
        shr   r0
        shr   r0
        clr   TX
        waitd 2
        set   TX
        cmpi  r4, 0
        beq   s0
        cmpi  r4, 1
        beq   s1
        cmpi  r4, 2
        beq   s2
        waitd 4
s2:     waitd 3
s1:     waitd 2
s0:     waitd 4
        dec   r2
        bne   sym
        dec   r3
        bne   byte
        clr   TX
        waitd 2
        set   TX
        waitd 100
        bra   loop
