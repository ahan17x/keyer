; Synthetic speaker: asynchronous NRZ (start bit, 8 data bits LSB first,
; stop bit), four data bytes and a checksum that makes the sum of the five
; bytes zero modulo 256.
.equ TX, uo3
.equ DIV, 1250                  ; 9600 baud at 12 MHz
        ldw   r1, DIV
        set   TX
loop:   pop   r0
        ldi   r4, 0
        ldi   r3, 4
        bra   first
byte:   pop   r0
first:  add   r4, r0
        call  send
        djnz  r3, byte
        neg   r4
        mov   r0, r4
        call  send
        bra   loop
send:   ldih  r0, 0xFF
        shl   r0
        ldi   r2, 10
        sett  r1
        waitd 1
        rcr   r0
s1:     wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, s1
        ret
