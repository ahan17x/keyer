; Synthetic speaker: one message is three commands of different lengths to
; a clocked serial device, each in its own chip select frame and each with
; its own fixed first byte: 0x9F and one byte, 0x02 and three bytes, 0xD8
; and two bytes. MSB first, 1 MHz at 60 MHz.
.equ CS, uo2
.equ SCK, uo3
.equ MOSI, uo4
        ldi   r1, 30            ; half a clock period, in cycles
        set   CS
loop:   pop   r0                ; wait for a message before the first frame
        sett  r1
        clr   CS
        ldi   r3, 0x9F
        call  send
        mov   r3, r0
        call  send
        waitd 1
        set   CS
        waitd 4
        clr   CS
        ldi   r3, 0x02
        call  send
        ldi   r4, 3
three:  pop   r3
        call  send
        djnz  r4, three
        waitd 1
        set   CS
        waitd 4
        clr   CS
        ldi   r3, 0xD8
        call  send
        pop   r3
        call  send
        pop   r3
        call  send
        waitd 1
        set   CS
        waitd 8
        bra   loop
send:   swap  r3                ; the byte to the high half: shl gives its MSB
        ldi   r2, 8
bit:    shl   r3
        wrc   MOSI
        waitd 1
        set   SCK
        waitd 1
        clr   SCK
        djnz  r2, bit
        ret
