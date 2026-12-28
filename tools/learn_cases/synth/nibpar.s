; Synthetic speaker: one wire, a start bit, then every half byte of the
; message MSB first followed by its even parity bit, then a stop bit.
; Three bytes a message. 20 kbit/s at 12 MHz.
.equ CLK_HZ, 12000000
.equ TX, uo5
        ldw   r1, CLK_HZ / 20000
        set   TX                ; idle high
loop:   ldi   r4, 3
        pop   r0
        sett  r1
        clr   TX                ; start bit
        waitd 1
byte:   swap  r0                ; the byte to the high half: shl gives its MSB
        ldi   r5, 2
half:   ldi   r3, 0             ; parity of this half
        ldi   r2, 4
bit:    shl   r0
        wrc   TX
        bcc   zero
        xori  r3, 1
zero:   waitd 1
        djnz  r2, bit
        outr  TX, r3
        waitd 1
        djnz  r5, half
        addi  r4, -1
        beq   stop
        pop   r0
        bra   byte
stop:   set   TX                ; stop bit
        waitd 3
        bra   loop
