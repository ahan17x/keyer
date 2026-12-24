; Synthetic speaker: a clock that never stops (the second thread), a sync
; line and two data lines. A frame is 20 bits on each data line: 0, 0, 1,
; then 16 data bits MSB first, then a parity bit that makes the number of
; ones even. Sync is high for the first 19 bits and low for the last. A
; message is four bytes: the first line's word, then the second's. With no
; message waiting when a frame begins, both lines send 0x8000.
.equ CK, uo2
.equ SYNC, uo3
.equ DX, uo4
.equ DY, uo5
        start
        rds   r7
        andi  r7, 0x40
        bne   clock
        ldi   r1, 40            ; one bit, in cycles
        sett  r1
frame:  ldw   r0, 0x8000
        mov   r3, r0
        waitd 1
        set   SYNC
        clr   DX
        clr   DY
        popnb r4
        bcc   go
        swap  r4
        pop   r0
        or    r0, r4
        pop   r3
        swap  r3
        pop   r4
        or    r3, r4
go:     waitd 2
        set   DX
        set   DY
        ldi   r2, 16
bit:    waitd 1
        shl   r0
        wrc   DX
        shl   r3
        wrc   DY
        djnz  r2, bit
        waitd 1
        clr   SYNC
        clr   DX
        clr   DY
        bra   frame
clock:  set   CK
        delay 8
        clr   CK
        delay 7
        bra   clock
