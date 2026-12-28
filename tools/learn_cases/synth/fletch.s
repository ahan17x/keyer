; Synthetic speaker: asynchronous NRZ (start bit, 8 data bits LSB first,
; stop bit), five data bytes followed by a Fletcher checksum: the sum of the
; bytes modulo 255, then the sum of the running sums modulo 255.
.equ TX, uo4
.equ DIV, 312                   ; 38400 baud at 12 MHz
        ldw   r1, DIV
        ldi   r7, 255
        set   TX
loop:   ldi   r4, 0             ; the sum
        ldi   r5, 0             ; the sum of the sums
        ldi   r3, 5
byte:   pop   r0
        sett  r1                ; the sums take a time that depends on the data: the timer hides it
        add   r4, r0
        cmp   r4, r7
        blo   f1
        sub   r4, r7
f1:     add   r5, r4
        cmp   r5, r7
        blo   f2
        sub   r5, r7
f2:     call  send
        dec   r3
        bne   byte
        sett  r1
        mov   r0, r4
        call  send
        sett  r1
        mov   r0, r5
        call  send
        bra   loop
send:   ldih  r0, 0xFF
        shl   r0
        ldi   r2, 10
        waitd 1
        rcr   r0
s1:     wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, s1
        ret
