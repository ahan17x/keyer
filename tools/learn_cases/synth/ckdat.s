; Synthetic speaker: select, clock and data on one port, written with one
; instruction where they change together: the clock falls and the data bit
; is put out in the same cycle; at the end select rises as clock and data
; fall. Three bytes, MSB first, data taken on the rising clock edge.
.equ CS, uio0
.equ CK, uio1
.equ DO, uio2
        ldi   r1, 18            ; half a clock period, in cycles
        ldi   r5, 0x03          ; select high, clock high, data low
        outb  r5
        ldi   r5, 0x07
        outoe r5
loop:   ldi   r4, 3
        pop   r0
        sett  r1
        clr   CS
        waitd 1
byte:   ldi   r2, 8
        swap  r0
bit:    shl   r0                ; the next bit to C
        ldi   r5, 0
        rcl   r5
        shl   r5
        shl   r5                ; data bit in place, clock low, select low
        outb  r5
        waitd 1
        set   CK
        waitd 1
        djnz  r2, bit
        dec   r4
        beq   done
        pop   r0
        bra   byte
done:   ldi   r5, 0x03
        outb  r5                ; select and clock high, data low, together
        waitd 3
        bra   loop
