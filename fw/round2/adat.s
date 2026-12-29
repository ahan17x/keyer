; adat.s: ADAT optical receiver, one channel and the user bits to the host.
;
; Listens to an ADAT stream (NRZI, 8.192 Mbit/s, 256 channel bits a frame) and
; hands over the user bits and one 24-bit channel of as many consecutive good
; frames as the host asks for.
;
; Pins    ui3 (pin 11): the stream. uo2 (pin 18): 1 = the line stood still for
;         longer than data can (thread 1 to thread 0). uio4 is not used and
;         never driven; no uio pin is touched.
; Host    Starts thread 0 at address 0, which starts thread 1 (its PC still 0
;         from reset). Request, in inbox 0: channel (0..7), number of frames n
;         (1..255); requests queue. Answer, in outbox 0, per frame: user bits
;         (first one = bit 3), then the sample's bits 23:16, 15:8, 7:0. n = 0
;         is ignored. Outbox 1 stays empty.
; Size    199 words: any tile.
; Limits  CLK_HZ 49.2 to 61.4 MHz (the .asserts below); the sender within 100
;         ppm of 8.192 Mbit/s. The host must keep room in the outbox: a PUSH
;         that blocks makes the receiver miss the next sync and lose frames.
; Facts   KR40.1 (NRZI), KR40.2 to KR40.6 (frame), KR40.7 (no gap), KR40.10,
;         KR40.11 (rate), KR40.13, KR40.14, KR40.16 (good frames), KR40.17 (bit
;         order), KR40.19 (edges at most 5 bits apart), KR40.21 (100 ppm).
;
; How it samples. A clocking bit's edge is awaited (WT0/WT1), and the 4 or 8
; data bits after it are read at fixed slots; that edge is slot 0 below. The
; wait sees the edge 0 or 1 cycle late, and the edges are rounded to a cycle, so
; with B cycles a bit, slot d is inside bit k for certain when
; k B + 1 <= 2 d < (k + 1) B - 2. The last bit before the next awaited edge is
; read by a BP1, whose two ways wait for the opposite level.
;
; How it decodes. The level after a clocking bit is always the opposite of the
; level before it, so it is not kept: W holds the data bits' levels only, and
; W ^ (W >> 1) is the data with the first bit of each nibble inverted: ^ 0x88.
; A byte is decoded while the next one is read: a = W before the next bit is
; shifted in, a ^= W after it, a >>= 1, a ^= 0x88.
;
; How it finds good frames. After a sync end (time 0) the line must stand still
; from bit 248.8 on and change between bit 254.3 and bit 259: then the next
; frame is good. (Data cannot do that: its edges are at most 5 bits apart, and
; the two times are 5.4 or more apart.) Thread 1 watches the line and sets uo2
; when no edge has come for 6.5 to 9 bits; such a gap before bit 248.8 is a
; break too. After anything but a good sync end, and for a new request: wait
; for the next gap, take the edge after it as a sync end, check the next one.

.equ CLK_HZ, 60000000
.equ FS,     8192000            ; channel bits a second (KR40.10, KR40.11)
.equ RX,     11                 ; ui3
.equ GAP,    18                 ; uo2

; the slot at which bit k after the awaited edge is read
.equ S3, ( 7 * CLK_HZ + 2 * FS) / (4 * FS)
.equ S4, ( 9 * CLK_HZ + 2 * FS) / (4 * FS)
.equ S6, (13 * CLK_HZ + 2 * FS) / (4 * FS)
.equ S7, S6 + 3                 ; no DELAY between: an instruction fits there
.equ S8, (17 * CLK_HZ + 2 * FS) / (4 * FS)
.equ S9, (19 * CLK_HZ + 2 * FS) / (4 * FS)

; DELAY operands (DELAY n takes n + 1 slots) that put them there
.equ D3, S3 - 11                ; bit 2's RCL is slot 9
.equ D4, S4 - S3 - 3            ; after bit 3's RCL
.equ D6, S6 - S4 - 5            ; after bit 4's RCL and two more
.equ D8, S8 - S7 - 3
.equ D9, S9 - S8 - 3

.equ TA, 2484 * CLK_HZ / (10 * FS) - 12   ; from slot 4 of a frame to bit 248.4
.equ TW, (46 * CLK_HZ + 5 * FS) / (10 * FS)   ; 4.6 bits: the sync end's window
.equ TG, 6 * CLK_HZ / FS                  ; 6 bits, plus the loop's 1 to 3

.assert D3 >= 0, "CLK_HZ too low: bit 3"
.assert D4 >= 0, "CLK_HZ too low: bit 4"
.assert D6 >= 0, "CLK_HZ too low: bit 6"
.assert 2 * S7 * FS >= 7 * CLK_HZ + FS, "CLK_HZ too high: S7 is before bit 7"
.assert D8 >= 0, "CLK_HZ too low: bit 8"
.assert D9 >= 0, "CLK_HZ too low: bit 9"
.assert 3 * CLK_HZ > 18 * FS, "CLK_HZ too low: slot 8 is past bit 2"
.assert 2 * CLK_HZ <= 15 * FS, "CLK_HZ too high: slot 8 is before bit 2"

; r0 n      frames still to give       r4 s   skip counter
; r1 cs     6 * channel + 1            r5     period TA
; r2 W      data levels, newest = bit 0  r6   period TW
; r3 a      the byte being decoded     r7     unused

start:  rds   r3
        andi  r3, 0x40
        bne   watch             ; thread 1
        start
        ldw   r5, TA
        ldi   r6, TW
        bra   main

; --- thread 1: uo2 = 1 after a gap; thread 0 clears it ------------------------
; r0 TG. Data's levels may change unseen between the waits: that only starts
; the 6 bits later, by at most 8 slots.
watch:  ldi   r0, TG
wl:     sett  r0
        setd  1
        wt1t  RX
        bcs   gl
        sett  r0
        setd  1
        wt0t  RX
        bcc   wl
        set   GAP               ; the line stands still, high
        wt0   RX
        bra   wl
gl:     set   GAP               ; ... low
        wt1   RX
        bra   wl

; --- thread 0: a request ------------------------------------------------------
main:   pop   r1                ; channel
        pop   r0                ; frames
        andi  r1, 7
        mov   r3, r1
        shl   r1
        add   r1, r3
        shl   r1
        inc   r1                ; 6 c + 1
        mov   r0, r0
        beq   main

; --- find a sync end: a gap, then an edge -------------------------------------
hunt:   clr   GAP
        wt1   GAP
        bp1   RX, hh
        wt1   RX                ; 0
        bra   first
hh:     wt0   RX                ; 0
        nop
first:  clr   GAP               ; 2
        nop
        sett  r5                ; 4, as at user, but this frame is not known good

; --- the next sync end: at 256 bits, or hunt --------------------------------
next:   waitd 1                 ; timing: the waits are for the line's edges, which the sender places; at worst (channel 7) this is reached at bit 248
        bp1   RX, nh            ; the level now; seen again from here on
        bp1   GAP, hunt         ; the line stood still inside the frame
        sett  r6
        setd  1
        wt1t  RX
        bcc   hunt              ; an edge before bit 254.3
        setd  1
        wt1t  RX                ; 0: the sync end
        bcs   hunt              ; 1: none by bit 259
        ldi   r2, 0x10          ; 2: as if nibble 0 came before the user bits
        bra   user              ; 3
nh:     bp1   GAP, hunt
        sett  r6
        setd  1
        wt0t  RX
        bcc   hunt
        setd  1
        wt0t  RX                ; 0
        bcs   hunt              ; 1
        ldi   r2, 0x0F          ; 2
        nop                     ; 3

; --- bits 1 to 4: the user bits ---------------------------------------------
user:   sett  r5                ; 4: time 0 of a good frame
        rdc   RX                ; 5: bit 1
        rcl   r2
        clr   GAP               ; the sync's
        rdc   RX                ; 8: bit 2
        rcl   r2
        delay D3
        rdc   RX                ; S3: bit 3
        rcl   r2
        delay D4
        bp1   RX, uh            ; S4: bit 4
        wt1   RX                ; 0
        shl   r2
        mov   r3, r2
        bra   pa                ; 3
uh:     wt0   RX                ; 0
        shl   r2
        inc   r2
        mov   r3, r2            ; 3

; --- groups 1 and 2, while the user bits go out ------------------------------
pa:     mov   r4, r1            ; 4
        rdc   RX                ; 5: bit 1
        rcl   r2
        xor   r3, r2
        rdc   RX                ; 8: bit 2
        rcl   r2
        delay D3
        rdc   RX                ; S3: bit 3
        rcl   r2
        delay D4
        rdc   RX                ; S4: bit 4
        rcl   r2
        shr   r3
        xori  r3, 0x88
        delay D6
        rdc   RX                ; S6: bit 6
        rcl   r2
        push  r3                ; the user bits
        rdc   RX                ; S7: bit 7
        rcl   r2
        delay D8
        rdc   RX                ; S8: bit 8
        rcl   r2
        delay D9
        bp1   RX, sh            ; S9: bit 9

; --- 6 c more groups: the last two are the channel's first byte --------------
sl:     wt1   RX                ; 0
        shl   r2
        mov   r3, r2
        bra   sk                ; 3
sb:     rdc   RX                ; 5: bit 1
        rcl   r2
        nop
        rdc   RX                ; 8: bit 2
        rcl   r2
        delay D3
        rdc   RX                ; S3: bit 3
        rcl   r2
        delay D4
        bp0   RX, sl            ; S4: bit 4
sh:     wt0   RX                ; 0
        shl   r2
        inc   r2
        mov   r3, r2            ; 3
sk:     djnz  r4, sb            ; 4; bound 42

; --- the second byte, while the first goes out -------------------------------
        rdc   RX                ; 5: bit 1
        rcl   r2
        xor   r3, r2
        rdc   RX                ; 8: bit 2
        rcl   r2
        delay D3
        rdc   RX                ; S3: bit 3
        rcl   r2
        delay D4
        rdc   RX                ; S4: bit 4
        rcl   r2
        shr   r3
        xori  r3, 0x88
        delay D6
        rdc   RX                ; S6: bit 6
        rcl   r2
        push  r3                ; bits 23 to 16
        rdc   RX                ; S7: bit 7
        rcl   r2
        delay D8
        rdc   RX                ; S8: bit 8
        rcl   r2
        delay D9
        bp1   RX, bh            ; S9: bit 9
        wt1   RX                ; 0
        shl   r2
        mov   r3, r2
        bra   pc                ; 3
bh:     wt0   RX                ; 0
        shl   r2
        inc   r2
        mov   r3, r2            ; 3

; --- the third byte, while the second goes out -------------------------------
pc:     nop                     ; 4
        rdc   RX                ; 5: bit 1
        rcl   r2
        xor   r3, r2
        rdc   RX                ; 8: bit 2
        rcl   r2
        delay D3
        rdc   RX                ; S3: bit 3
        rcl   r2
        delay D4
        rdc   RX                ; S4: bit 4
        rcl   r2
        shr   r3
        xori  r3, 0x88
        delay D6
        rdc   RX                ; S6: bit 6
        rcl   r2
        push  r3                ; bits 15 to 8
        rdc   RX                ; S7: bit 7
        rcl   r2
        delay D8
        rdc   RX                ; S8: bit 8
        rcl   r2
        delay D9
        bp1   RX, ch            ; S9: bit 9
        wt1   RX                ; 0
        shl   r2
        bra   last              ; 2
ch:     wt0   RX                ; 0
        shl   r2
        inc   r2                ; 2
last:   mov   r3, r2            ; nothing is read now: decode at once
        shr   r3
        xor   r3, r2
        xori  r3, 0x88
        push  r3                ; bits 7 to 0
        djnz  r0, more
        jmp   main
more:   jmp   next
