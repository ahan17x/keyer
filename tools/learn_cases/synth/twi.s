; Synthetic speaker: two open-drain wires, clock and data. Start: the data
; line falls while the clock is high. Three bytes, MSB first, each followed
; by a ninth clock pulse with the data line released (the receiver would
; acknowledge there). Stop: the data line rises while the clock is high.
.equ SCL, uio0
.equ SDA, uio1
        od    SCL
        od    SDA
loop:   pop   r0
        swap  r0
        clr   SDA               ; start
        delay 3
        clr   SCL
        ldi   r4, 3
byte:   ldi   r2, 8
bit:    shl   r0
        wrc   SDA
        delay 2
        set   SCL
        delay 4
        clr   SCL
        djnz  r2, bit
        set   SDA               ; released for the acknowledge
        delay 3
        set   SCL
        delay 4
        clr   SCL
        djnz  r4, more
        clr   SDA               ; stop
        delay 3
        set   SCL
        delay 3
        set   SDA
        delay 40
        bra   loop
more:   pop   r0
        swap  r0
        bra   byte
