; Synthetic speaker: clocked serial frame on bidirectional pins, three data
; bytes LSB first followed by the XOR of the three. 16 cycles a bit.
.equ CS, uio0
.equ SCK, uio1
.equ MOSI, uio2
        ldi   r1, 8             ; half a clock period, in cycles
        set   CS
        oen   CS
        oen   SCK
        oen   MOSI
loop:   pop   r0
        ldi   r4, 0             ; checksum
        ldi   r3, 3
        clr   CS
        sett  r1
        bra   first
byte:   pop   r0
first:  xor   r4, r0
        call  send
        djnz  r3, byte
        mov   r0, r4
        call  send
        waitd 1
        set   CS
        waitd 4
        bra   loop
send:   ldi   r2, 8
sb:     shr   r0
        wrc   MOSI
        waitd 1
        set   SCK
        waitd 1
        clr   SCK
        djnz  r2, sb
        ret
