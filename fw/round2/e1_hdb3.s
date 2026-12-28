; e1_hdb3.s: one end of an E1 line, 2048 kbit/s, HDB3, G.704 frames, full duplex.
;
; Thread 0 sends without a break: slot 0 is 0x9B and 0xDF / 0xFF in turn (bit A
; of the second kind), slots 1 and 2 are the next two inbox bytes (0xFF where
; there is none), slots 3 to 31 are 0xFF. Thread 1 recovers the bit clock and
; the frames of the received signal and pushes its slots 1 and 2.
;
; Pins    uio4 TP, uio5 TN (out); ui3 RP, ui4 RN (in); uo2 = 1 while thread 1
;         is aligned (thread 0 sends A = 0 then). uio0 and uio7:6 stay inputs;
;         only their output registers change.
; Host    thread 0's inbox: bytes to send. Thread 1's outbox: slot 1, slot 2 of
;         every frame while aligned (dropped if the outbox is full: the host
;         has a frame, 125 us, for two bytes). The host starts thread 0 at 0;
;         thread 0 starts thread 1 (also at 0, told apart by RDS bit 6).
; Limits  CLK_HZ 60 or 50 MHz (24 cycles a bit at least, and a fraction of a
;         cycle under one half). Tile 0 only (more than 256 words). An inbox
;         message starts in the next frame or the one after it; the first in
;         the second frame sent. Alignment is searched by the sheet's rule, so
;         each false signal in the data met on the way costs two frames; with
;         random data in all 31 slots that can add up to more than 12 frames.
; Facts   KR21.1 .2 .3 .4 .5 .6 .7 (rate, pulse, jitter), .8 .9 .10 .11 (HDB3),
;         .12 to .16 (frame), .17 .24 .26 (bit A), .19 (idle slots), .20
;         (loss), .21 .22 .23 (alignment), .27 (jitter to accept).
;
; Both timers tick every cycle (SETT 1), so WAITD k adds k cycles to an exact
; time base however long the code between two WAITDs took.

.equ CLK_HZ, 60000000
.equ TP, 4
.equ TN, 5
.equ RP, 11
.equ RN, 12
.equ ALN, 18                    ; 1: thread 1 is aligned

.equ FRM, CLK_HZ / 8000         ; cycles in a frame (125 us, 256 bits)
.equ BT,  FRM / 256             ; whole cycles in a bit: 29 (60 MHz), 24 (50 MHz)
.equ FR,  FRM % 256             ; and 256ths of a cycle: 76, 106
.assert BT >= 24, "CLK_HZ is too low: 24 cycles a bit are needed"
.assert FR < 128, "the fraction of a cycle in a bit must be under one half"

; sending
.equ K1,  (CLK_HZ / 4096000) & ~1   ; pulse width, even (thread 0 has the even cycles): 14, 12
.equ K2,  BT - K1               ; end of a pulse to the next rising edge
.equ S2,  8                     ; a space bit is waited for in two parts
.equ S1,  BT - S2

; receiving
.equ TE,  BT - 1                ; the next bit after a mark sampled late in the pulse,
.equ TL,  BT + 1 + 3 * FR / 256 ; early in it,
.equ TLL, BT + 6                ; and before it
.equ TV,  BT + 1                ; after a V
.equ H,   BT * 10 / 24          ; a linear bit: from the middle to the sample
.equ M,   BT - H                ; and from the sample to the middle

; ============================================================ start
        rds   r0
        andi  r0, 0x40
        beq   t0
        jmp   rx

; ============================================================ thread 0: send
; r0 c     count, scratch
; r1 D     the data bits still to send, inverted, next one in bit 15; the
;          zeros SHL brings in are the ones of slot 3
; r2 P     bits 5:4 last mark (10: negative, 01: positive), bit 0: the number
;          of B marks since the last V is odd
; r3 acc   bits 15:8 fraction of a cycle owed, bits 7:0 bits sent in the frame
; r4 st    what one bit adds to acc
; r5 k     0xE000: D >= k means three 0s next; as pin levels: no pulse
; r6 m     0x2000: marks the third of them, the place of V, as a mark
; r7 f     where the next frame starts, fa or nf
;
; Time runs over M points (the end of a pulse or where one would end). From
; M to M is BT cycles, or BT + 1 when acc carries. A pulse rises K2 after M.
t0:     clr   TP
        clr   TN
        oen   TP
        oen   TN
        ldi   r1, 0             ; slots 1 and 2 of the first frame: 0xFF
        ldi   r2, 0x20
        ldi   r3, 0
        ldw   r4, (FR << 8) | 1
        ldw   r5, 0xE000
        ldw   r6, 0x2000
        ldi   r0, 1
        sett  r0
        start

; ---- slot 0 with the alignment signal: 1 0 0 1 1 0 1 1
fa:     call  mk
        ldi   r7, nf
        call  sk
        call  sk
        call  mk
        call  mk
        call  sk
        call  mk
        jmp   o0
; ---- slot 0 without it: 1 1 A 1 1 1 1 1
nf:     call  mk
        ldi   r7, fa
        call  mk
        bp1   ALN, nf0
        call  mk
        bra   nf1
nf0:    call  sk
nf1:    call  mk
        call  mk
        call  mk
        call  mk
        jmp   o0

; ============================================================ thread 1: receive
; r0 r     scratch
; r1 S     the last 16 bits, inverted, the newest in bit 0 (decoded by the
;          state machine; raw marks from `bit`)
; r2 T     the 16 bits before them (state machine only)
; r3 cnt   bits left in the state machine or in a waiting loop
; r4 pol   where to enter the state machine: lp after a + mark, ln after a -
; r5 ep    what follows the state machine: conf, chk1 or dat
; r6 pat   S[6:0] of a frame alignment signal, or more than 0x7F: do not look
; r7 q     searching: cnt when the signal was found (0x8000: at its place in
;          frame n + 2); aligned: frames since the last right alignment signal
;
; Bits are numbered from the last bit of slot 0 = bit 0; the frame alignment
; signal is bits -6 to 0, slot 1 bits 1 to 8, slot 2 bits 9 to 16.
;
; Clock: a mark is 12 to 16 cycles long. A bit is sampled twice, 6 cycles
; apart, so that a mark may be 6 cycles late or some 12 early; wanted is the
; first sample a third into the pulse. 8 cycles after it the line is read
; again: still high, the next bit is TL long, else TE; seen by the second
; sample only, TLL.

; ---- state machine, one half for each sign of the last mark. HDB3: a mark of
; the same sign as the last is a V, it and the three bits before it are 0s.
; The order of the blocks keeps the sampling BP1s within 32 words of bn and bp.
; bnl, vpl, bpl, vnl: the mark was seen by the second sample.
bnl:    shl   r1                ; - after +: a 1
        rcl   r2
        djnz  r3, bnl1
        jmp   evnl
bnl1:   mov   r0, r1
        andi  r0, 0x7F
        xor   r0, r6
        beq   cdnl
        bra   lwn
lp:     waitd BT                ; after a space, + was last
        bp1   RN, bn
        bp1   RP, vp
spp:    setc
        bp1   RN, bnl
        bp1   RP, vpl
        rcl   r1
        rcl   r2
        djnz  r3, lp
        jmp   evp
vpl:    shl   r1                ; + after +: V
        rcl   r2
        ori   r1, 0x0F
        djnz  r3, lwp
        jmp   evpl
lwp:    waitd TLL
        bp1   RN, bn
        bra   spp
vp:     shl   r1
        rcl   r2
        ori   r1, 0x0F
        djnz  r3, vpw
        jmp   evp
vpw:    waitd TV
        bp1   RN, bn
        bra   spp
ltp:    waitd TL
        bp1   RN, bn
        bra   spp

bn:     shl   r1                ; - after +: a 1
        rcl   r2
        djnz  r3, bn1
        jmp   evn
bn1:    rdc   RN
        mov   r0, r1
        andi  r0, 0x7F
        xor   r0, r6
        beq   cdn
        bcs   ltn
        waitd TE
        bp1   RP, bp
        bra   spn
vnw:    waitd TV
        bp1   RP, bp
        bra   spn
bp:     shl   r1                ; + after -: a 1
        rcl   r2
        djnz  r3, bp2
        jmp   evp
bp2:    rdc   RP
        mov   r0, r1
        andi  r0, 0x7F
        xor   r0, r6
        beq   cdp
        bcs   ltp
        waitd TE
        bp1   RN, bn
        bra   spp

ltn:    waitd TL
        bp1   RP, bp
        bra   spn
lwn:    waitd TLL
        bp1   RP, bp
        bra   spn
ln:     waitd BT                ; after a space, - was last
        bp1   RP, bp
        bp1   RN, vn
spn:    setc
        bp1   RP, bpl
        bp1   RN, vnl
        rcl   r1
        rcl   r2
        djnz  r3, ln
        jmp   evn
vn:     shl   r1                ; - after -: V
        rcl   r2
        ori   r1, 0x0F
        djnz  r3, vn1
        jmp   evn
vn1:    bra   vnw
vnl:    shl   r1
        rcl   r2
        ori   r1, 0x0F
        djnz  r3, vnl1
        jmp   evnl
vnl1:   bra   lwn
bpl:    shl   r1                ; + after -: a 1
        rcl   r2
        djnz  r3, bpl1
        jmp   evpl
bpl1:   mov   r0, r1
        andi  r0, 0x7F
        xor   r0, r6
        bne   lwp
        mov   r7, r3            ; found the signal: 3 more bits show whether
        ldi   r3, 3             ; its last mark was the B of B00V
        bra   lwp
cdp:    mov   r7, r3
        ldi   r3, 3
        bra   ltp
cdn:    mov   r7, r3
        ldi   r3, 3
        bra   ltn
cdnl:   mov   r7, r3
        ldi   r3, 3
        bra   lwn

; ---- the state machine is done (cnt = 0): one more bit, then on at ep
evp:    ldi   r4, lp
        call  bit0
        jmpr  r5
evn:    ldi   r4, ln
        call  bit0
        jmpr  r5
evpl:   ldi   r4, lp
        call  bit0l
        jmpr  r5
evnl:   ldi   r4, ln
        call  bit0l
        jmpr  r5

; ---- conf: three bits after a found alignment signal. If its last 1 has
; become a 0 it was none, search on.
conf:   ldi   r0, 0x20          ; (bit 4 is done)
        call  bit               ; 5
        tst   r1, r0
        bne   back
        call  bit               ; 6
        shl   r7                ; 0: found at its place in frame n + 2
        beq   algn
        call  bit               ; 7
        addi  r7, 12            ; 0xFFF4 to 0xFFFE: 1 to 6 bits after the place
        bcs   back              ; in n + 2, so partly in it: search on after it
        call  bit               ; 8: this is a frame n
        ldi   r5, chk1
        ldi   r7, 4
        call  bit               ; 9
        ldi   r3, 239
        bra   ent
back:   call  lbit              ; 6 or 8. No search but this one can find a
        ldih  r3, 0xC0          ; signal with cnt = 0xFFFA to 0xFFFF
        jmpr  r4

; wait r3 + 1 bits, then the state machine with cnt = q and S = 1111...
ent:    call  bit
        djnz  r3, ent
        mov   r3, r7
        call  lbit
        ldi   r1, 0
        jmpr  r4

; ---- chk1: frame n + 1, the state machine took bits -6 to -3. Bit 2 of the
; slot (bit -6) must be 1.
chk1:   ldi   r0, 0x20          ; (bit -2 is done)
        call  bit               ; -1
        tst   r1, r0
        bne   chkf
        call  bit               ; 0
        ldi   r5, conf
        ldi   r7, 7
        call  bit               ; 1
        ldih  r7, 0x80          ; found at its place: q = 0x8000
        call  bit               ; 2
        ldi   r3, 246           ; enter at bit -6 of frame n + 2
        bra   ent
chkf:   call  bit               ; 0
        ldi   r5, conf
        ldi   r7, 0
        call  bit               ; 1
        ldi   r3, 254           ; search from bit 1 of frame n + 2
        bra   ent

; ---- aligned
algn:   call  bit               ; 7
        set   ALN
        ldi   r5, dat
        call  bit               ; 8
        ldi   r7, 0
        ldih  r6, 0xFF
        call  bit               ; 9
        ldi   r3, 239
alw:    call  bit               ; to bit -8
        djnz  r3, alw
        ldi   r3, 31            ; the state machine takes bits -6 to 24
        call  lbit              ; bit -7
        jmpr  r4

dat:    rcr   r1                ; (bit 25 is done) undo its shift: S[15:8] is
        call  bit               ; 26    slot 2, T slot 0 and slot 1
        rcr   r1
        mov   r6, r1
        call  bit               ; 27
        mov   r0, r2
        not   r0
        call  bit               ; 28
        pushnb r0
        swap  r6
        call  bit               ; 29
        not   r6
        pushnb r6
        call  bit               ; 30
        ldih  r6, 0xFF          ; do not look for the signal
        swap  r2
        call  bit               ; 31
        andi  r2, 0x7F
        inc   r7
        call  bit               ; 32
        cmpi  r2, 0x64
        beq   datg
        call  bit               ; 33
        cmpi  r7, 6             ; third wrong one in a row
        beq   lost
datw:   call  bit               ; 34
        ldi   r3, 214
        bra   alw
datg:   call  bit               ; 33
        ldi   r7, 0
        bra   datw

lost:   call  bit
        clr   ALN
        ldi   r6, 0x64
        call  bit
        ldi   r5, conf
        ldi   r3, 0
        call  lbit
        ldi   r1, 0
        jmpr  r4

; ---- one bit outside the state machine: keeps the clock, notes the sign of a
; mark in pol, shifts it into S (C: the bit that leaves S). Two slots are free
; between calls. bit0, bit0l: the first bit after the state machine.
bit0:   waitd BT
        bp1   RP, bitp
        bp1   RN, bitn
        setc
        bp1   RP, bitpl
        bp1   RN, bitnl
        rcl   r1
        waitd M
        ret
bit:    waitd H
        bp1   RP, bitp
        bp1   RN, bitn
        setc
        bp1   RP, bitpl
        bp1   RN, bitnl
        rcl   r1
        waitd M
        ret
bitp:   ldi   r4, lp
        shl   r1
        nop
        bp1   RP, bitl
        waitd M - 1
        ret
bitn:   ldi   r4, ln
        shl   r1
        bp1   RN, bitl
        waitd M - 1
        ret
bitl:   waitd M + TL - BT
        ret
bitpl:  ldi   r4, lp
        shl   r1
        waitd M + 4
        ret
bitnl:  ldi   r4, ln
        shl   r1
        waitd M + 4
        ret
bit0l:  waitd BT + 4
        bp1   RP, bitp
        bp1   RN, bitn
        setc
        bp1   RP, bitpl
        bp1   RN, bitnl
        rcl   r1
        waitd M
        ret

; ---- the last bit before the state machine: ends at the sample, not after it
lbit:   waitd H
        bp1   RP, lbp
        bp1   RN, lbn
        setc
        bp1   RP, lbp
        bp1   RN, lbn
        rcl   r1
        ret
lbp:    ldi   r4, lp
        shl   r1
        ret
lbn:    ldi   r4, ln
        shl   r1
        ret

; ---- start: search from the first mark on
rx:     ldi   r0, 1
        ldi   r1, 0
        ldi   r3, 0
        ldi   r5, conf
        ldi   r6, 0x64          ; 0011011 inverted
rx1:    bp1   RP, rxp
        bp1   RN, rxn
        bra   rx1
rxp:    sett  r0
        jmp   lp
rxn:    sett  r0
        jmp   ln

; ============================================================ thread 0: slots 1 to 31
; ---- the last bit of slot 0 and slots 1 and 2, HDB3 coded as they go out
o0:     waitd K1                ; end of the pulse before
        outb  r5
one:    xori  r2, 0x31          ; a mark: the other sign, one more B
        add   r3, r4
        bcs   onel
        waitd K2
        outb  r2
        shl   r1                ; C = 1: a 0 is next; Z: only ones are left
        bcs   z1
        bne   o0
        call  mk
        bra   ones
onel:   waitd K2 + 1
        outb  r2
        shl   r1
        bcs   z1
        bne   o0
        call  mk
        bra   ones

z1:     tst   r2, r4            ; a 0 after a mark; Z = 0: odd
        waitd K1
        outb  r5
        bne   odd
        cmp   r1, r5
        bcc   eb
sp:     add   r3, r4            ; a space, from M to M
        bcs   spl
        waitd S1
sm:     shl   r1
        tst   r2, r4
        waitd S2
        bcc   one
        bne   odd
        cmp   r1, r5
        bcs   sp
eb:     xori  r2, 0x31          ; 0000, even: B00V. B goes out now
        waitd K2
        outb  r2
        xori  r2, 0x30          ; V is coded as a mark (one: toggles sign and
        xor   r1, r6            ; parity), so turn the sign here first
        shl   r1
        add   r3, r4
        waitd K1
        outb  r5
        bcc   sp
        add   r3, r4            ; two steps of acc carry once at most
spl:    waitd S1 + 1
        bra   sm

odd:    cmp   r1, r5
        bcs   sp
        xori  r2, 0x30          ; 0000, odd: 000V
        xor   r1, r6
        shl   r1
        add   r3, r4
        bcs   obl
        waitd BT
        bra   sp
obl:    waitd BT + 1
        bra   sp

; ---- the ones up to the end of slot 31. Meanwhile the next slots 1 and 2
ones:   call  mk
        ldi   r1, 0xFF
        popnb r1                ; leaves 0xFF when there is no byte
        call  mk
        ldi   r0, 0xFF
        popnb r0
        call  mk
        swap  r1
        or    r1, r0
        call  mk
        not   r1
        mov   r0, r3            ; bits sent so far
        call  mk
        not   r0
        andi  r0, 0xFF
        call  mk
        dec   r0
on1:    call  mk
        djnz  r0, on1
        jmpr  r7

; ---- one mark / one space, called while the pulse before it is still high
mk:     waitd K1
        outb  r5
        xori  r2, 0x31
        add   r3, r4
        bcs   mkl
        waitd K2
        outb  r2
        ret
mkl:    waitd K2 + 1
        outb  r2
        ret
sk:     waitd K1
        outb  r5
        add   r3, r4
        bcs   skl
        waitd K2
        ret
skl:    waitd K2 + 1
        ret
