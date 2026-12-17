; xy2_100.s - XY2-100 galvanometer controller (task 37), thread 0 only.
;
; What it does: Keyer is the controller of an XY2-100 scan head. It sends one
; 20-bit frame per 20 clock periods on X and on Y at once, with no gap
; between frames (K37.7): C2 C1 C0 = 0 0 1 (K37.4), then the 16-bit position
; D15..D0 MSB first, then P, even parity over all 20 bits (K37.1, K37.3).
; SYNC is 1 for the first 19 bits and 0 for P (K37.5). Data and SYNC change
; just after CLK rises and are sampled by the head when CLK falls (K37.6).
; A new point goes out in the frame after the one in which its first byte
; was seen in the inbox; when there is none, the last point is repeated.
;
; Pins (push-pull outputs): CLK = uio4, SYNC = uio5, X = uio6, Y = uio7.
; uio0-3 stay inputs. At reset the four pins are pulled high; the start
; drives CLK, X and Y low and SYNC high (no change on SYNC).
;
; Host interface: thread 0's inbox takes points of 4 bytes, X high, X low,
; Y high, Y low (16-bit unsigned). The outbox is not used. Thread 1 is
; not used.
;
; Timing: the bit period is PER = CLK_HZ / XY_HZ core cycles (rounded), on
; thread 0's timer: every CLK rise is on a tick (WAITD 1), so every period
; is PER cycles (24/26 alternating at 50 MHz, 25 on average). The CLK fall
; is 7 + DX slots after the rise slot (14 cycles at 50 and 60 MHz, half a
; period at slower bit rates); every SYNC/X/Y change is 2 to 10 cycles after
; the rise and at least 4 cycles before the fall. Rule 1: CLK falls when the
; pins are enabled, the first point is read, then the timer is started, so
; the first rise is at least PER cycles after the fall.
;
; Limits: PER must be at least 24 cycles (the C-bit iterations take 12 slots,
; .assert below), so XY_HZ <= CLK_HZ / 24. A point is taken from the inbox
; only once its first byte has been seen there a frame earlier, and its four
; bytes are then read with POPNB: this relies on the host sending the four
; bytes of a point back to back (one per 64 cycles while the inbox has
; room), so they are all there 20 bit periods later. One point per frame.
;
; TASK.md facts relied on: K37.1, K37.2, K37.3, K37.4, K37.5, K37.6, K37.7,
; K37.9 (STATUS not used), K37.11, K37.12, K37.14.
;
; Registers: r0/r1 X/Y shift registers, r2 bit counter, r3/r4 the current
; point X/Y, r5/r6 X/Y parity (bit 0), r7 inbox flag: 0 = a point is waiting,
; 2 = none (always even, so ADC r5, r7 changes only bits above bit 0).

        .equ CLK_HZ, 60000000
        .equ XY_HZ, 2000000

        .equ PER, (CLK_HZ + XY_HZ / 2) / XY_HZ   ; cycles per bit
        .equ HS, PER / 4                          ; slots in half a period
        .equ DX, (HS - 7) * (HS > 7)              ; extra high-phase slots
        .assert PER >= 24, "XY_HZ too high for this clock: a bit needs 12 slots"
        .assert PER <= 65535, "XY_HZ too low: the timer period is 16 bits"
        .assert DX <= 255, "XY_HZ too low for DELAY"

        .equ CLK, uio4
        .equ SYNC, uio5
        .equ XP, uio6
        .equ YP, uio7

start:  ldi   r0, 0x20          ; uio_out: SYNC = 1, CLK = X = Y = 0
        outb  r0
        ldi   r0, 0xF0
        outoe r0                ; drive uio4-7: CLK falls (rule 1)
        pop   r3                ; the first point (no rise before it, rule 2)
        swap  r3
        pop   r0
        or    r3, r0            ; r3 = X
        pop   r4
        swap  r4
        pop   r0
        or    r4, r0            ; r4 = Y
        ldw   r0, PER
        sett  r0                ; first rise PER cycles from here

; ---------------------------------------------------------------- frame B:
; no point waiting: send the current point again (r3, r4).
; Slot numbers count from the WAITD that starts the bit (slot 0).
fb:     waitd 1                 ; C2
        set   CLK               ; 1 rise
        set   SYNC              ; 2
        clr   XP                ; 3  C2 = 0
        clr   YP                ; 4
        mov   r0, r3            ; 5
        mov   r1, r4            ; 6
        delay DX                ; 7
        clr   CLK               ; 8 + DX fall
        ldi   r5, 1             ; parity starts at 1: C0 is a one
        ldi   r6, 1
        waitd 1                 ; C1
        set   CLK
        rds   r7                ; flag: inbox empty -> 2, else 0
        andi  r7, 1
        add   r7, r7
        ldi   r2, 16
        nop
        delay DX
        clr   CLK
        waitd 1                 ; C0
        set   CLK
        set   XP                ; C0 = 1
        set   YP
        nop
        nop
        nop
        delay DX
        clr   CLK
        ; falls through to the data bits

; ---------------------------------------------------------------- data bits
data:   waitd 1                 ; D15..D0
        set   CLK               ; 1 rise
        shl   r0                ; 2
        wrc   XP                ; 3
        adc   r5, r7            ; 4 parity X (r7 even)
        shl   r1                ; 5
        wrc   YP                ; 6
        delay DX                ; 7
        clr   CLK               ; 8 + DX fall (C still holds the Y bit)
        adc   r6, r7            ; 9 parity Y
        djnz  r2, data          ; 10

        waitd 1                 ; P
        set   CLK
        clr   SYNC              ; SYNC low for the parity bit
        outr  XP, r5
        outr  YP, r6
        tst   r7, r7            ; Z = 1: a point is waiting
        nop
        delay DX
        clr   CLK
        beq   fa
        bra   fb

; ---------------------------------------------------------------- frame A:
; a point has been waiting since the previous frame: read its 4 bytes.
fa:     waitd 1                 ; C2
        set   CLK
        set   SYNC
        clr   XP
        clr   YP
        popnb r3                ; X high
        swap  r3
        delay DX
        clr   CLK
        popnb r0                ; X low
        or    r3, r0
        popnb r4                ; Y high
        waitd 1                 ; C1
        set   CLK
        swap  r4
        popnb r0                ; Y low
        or    r4, r0
        mov   r0, r3
        mov   r1, r4
        delay DX
        clr   CLK
        rds   r7                ; flag: inbox empty -> 2, else 0
        andi  r7, 1
        add   r7, r7
        waitd 1                 ; C0
        set   CLK
        set   XP
        set   YP
        ldi   r5, 1
        ldi   r6, 1
        ldi   r2, 16
        delay DX
        clr   CLK
        bra   data
