; Synthetic speaker (docs/LEARN.md, learner development): a frame of
; fifteen characters 8N1 LSB first. The bit timer is restarted for every
; character and the sender takes its time between two of them, so the gap
; between characters is not the stop time and not a whole number of bits.
; 115200 baud at 50 MHz.
.equ CLK_HZ, 50000000
.equ BAUD, 115200
.equ DIV, (CLK_HZ + BAUD / 2) / BAUD
.equ TX, uo5
        ldw   r1, DIV
        set   TX                ; idle high
loop:   ldi   r4, 15
char:   pop   r0
        ldih  r0, 0xFF          ; ones above the data: stop bit and idle
        shl   r0                ; bit 0 = start bit
        ldi   r2, 10
        sett  r1
        waitd 1
        rcr   r0
bit:    wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, bit
        delay 200               ; the sender is busy with something else
        delay 99
        djnz  r4, char
        waitd 20                ; and rests after a frame
        bra   loop
