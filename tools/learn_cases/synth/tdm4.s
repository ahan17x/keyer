; Synthetic speaker: a bit clock that never stops (the second thread), a
; frame sync and one data line with four 8-bit slots to a frame. Frame
; sync is high during the first slot. Every slot sends one inbox byte, MSB
; first, if one waits when the slot begins (non-blocking), else 0: a
; message is one byte and goes into whichever slot comes next.
.equ BCK, uo2
.equ FS, uo3
.equ SD, uo4
        start
        rds   r7
        andi  r7, 0x40
        bne   clock
        ldi   r1, 24            ; one bit, in cycles
        sett  r1
frame:  set   FS
        call  slot
        clr   FS
        call  slot
        call  slot
        call  slot
        bra   frame
slot:   ldi   r0, 0
        popnb r0
        swap  r0
        ldi   r2, 8
bit:    waitd 1
        shl   r0
        wrc   SD
        djnz  r2, bit
        ret
clock:  set   BCK
        delay 4
        clr   BCK
        delay 3
        bra   clock
