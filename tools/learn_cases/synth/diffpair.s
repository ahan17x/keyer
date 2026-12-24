; Synthetic speaker: a pair of lines that always change together. Idle: P
; high, N low. A frame: both low for two bit times, then 16 bits LSB first
; (1: P high, N low; 0: P low, N high), then both high for one bit time,
; then idle.
.equ P, uio2
.equ N, uio3
        ldi   r1, 44            ; one bit, in cycles
        ldi   r5, 0x04
        outb  r5
        ldi   r5, 0x0C
        outoe r5
loop:   pop   r0
        pop   r3
        swap  r3
        or    r0, r3
        sett  r1
        ldi   r5, 0
        outb  r5                ; both low
        waitd 2
        ldi   r2, 16
bit:    ldi   r5, 2
        ldi   r6, 0
        shr   r0
        sbc   r5, r6            ; 1 for a 1, 2 for a 0
        shl   r5
        shl   r5
        outb  r5
        waitd 1
        djnz  r2, bit
        ldi   r5, 0x0C
        outb  r5                ; both high
        waitd 1
        ldi   r5, 0x04
        outb  r5                ; idle
        waitd 4
        bra   loop
