; dcf77.s: the demodulated output of a DCF77 time-signal receiver.
;
; What it does. Thread 0 takes one minute's time code at a time from its
; inbox and sends it on DATA as second marks in real time, minute after
; minute: mark k (0-58) rises k s after mark 0 and is high 100 ms for a 0,
; 200 ms for a 1; second 59 has no mark (K13.1, K13.2). The firmware adds
; mark 0 = 0 (K13.6), mark 20 = 1 (K13.7) and the parity bits P1 (mark 28),
; P2 (35), P3 (58) that make marks 21-28, 29-35 and 36-58 hold an even
; number of ones (K13.14). Unused bits of the message are not sent and not
; in a parity. No leap second (K13.12).
;
; Pin. DATA = uo5 (pin 21), push-pull: low = full carrier (idle, and from
; reset), high = carrier reduced (K13.16).
;
; Host interface (thread 0 only). Inbox: 9-byte messages, one per minute,
; each field least significant bit first:
;   B0 marks 1-8, B1 marks 9-16 (bit 6 call bit, bit 7 A1), B2 bit 0 Z1,
;   bit 1 Z2, bit 2 A2 (marks 17-19), B3 minute (7 bits, marks 21-27),
;   B4 hour (6 bits, 29-34), B5 day (6 bits, 36-41), B6 weekday (3 bits,
;   42-44), B7 month (5 bits, 45-49), B8 year (8 bits, 50-57).
; The content is not checked. The outbox is never written.
;
; Timing. One timer tick = 1 ms = CLK_HZ/1000 cycles, set once at start and
; never restarted, so every edge is on one tick grid (no drift, K13.15);
; every pin write is the instruction right after the WAITD that times it.
;  - Idle: when a message has arrived (all 9 bytes popped and laid out,
;    about 285 slots), one 100 ms lead-in pulse rises on the next tick: at
;    most 13 ms after the last byte at 50 kHz, 7 ms at 100 kHz, 1 ms (the
;    next tick) at 50 and 60 MHz. Mark 0 rises exactly 2.000 s after it. The
;    lead-in stands for mark 58 of the minute before and is read as one
;    "unknown" bit (K13.18, K13.19). The parity bits are added while the
;    line waits after the lead-in.
;  - Back to back: when second 59 begins, if the inbox holds a byte the next
;    message is popped and coded during second 59 and its mark 0 rises
;    exactly 60 s after this frame's mark 0. If the inbox is empty the line
;    stays low and the next message starts again with a lead-in (K13.20:
;    sigrok flags that pause; allowed, not judged).
;
; Limits. CLK_HZ must be a multiple of 1000 and at most 65 535 000 (the tick
; is a 16-bit period); TASK's five clocks give ticks of 60000, 50000, 100,
; 50 and 2 cycles. At 2 kHz (1 slot a tick) the coding during second 59
; makes some WAITDs complete late, but the deadline grid catches up before
; mark 0, so every mark keeps its time; only the lead-in after an idle line
; comes late there (about 285 ms after the last byte instead of <= 20 ms).
; A message whose bytes stop arriving stalls the firmware in POP.
; Fact ids relied on: K13.1, K13.2, K13.6, K13.7, K13.9-K13.11 (bit places,
; given by the host), K13.12, K13.14, K13.15, K13.16, K13.18, K13.19, K13.20.

        .equ  CLK_HZ, 60000000
        .equ  TICK, CLK_HZ / 1000           ; cycles per 1 ms tick
        .assert CLK_HZ % 1000 == 0, "CLK_HZ must be a whole number of kHz"
        .assert TICK >= 1, "CLK_HZ too low"
        .assert TICK <= 65535, "CLK_HZ too high for a 1 ms tick"
        .equ  DATA, uo5

; Registers: r0-r3 the frame chain, 64 bits: bit j = mark j + 1, so r0 bit 0
; is the next mark to send (r0 marks 1-16, r1 17-32, r2 33-48, r3 49-58);
; r4 marks left / bit count, r5 field / loop count, r6 scratch,
; r7 path flag (0 = after an idle line, 1 = back to back).

start:  ldw   r7, TICK
        sett  r7                    ; 1 ms ticks from here on, never restarted
        clr   DATA
idle:   ldi   r7, 0                 ; line idle: lead-in once the message is in
        bra   get

; ---- the mark loop ---------------------------------------------------------
; Entered at zero (mark 0, always 0) with DATA just set and r4 = 59.
common: ldi   r5, 3
cw:     waitd 200
        djnz  r5, cw
        dec   r4
        beq   last                  ; mark 58 was the last of the minute
        shr   r3                    ; C = bit of the next mark
        rcr   r2
        rcr   r1
        rcr   r0
        waitd 200                   ; the next second begins
mark:   set   DATA
        bcs   one
zero:   waitd 100
        clr   DATA                  ; 100 ms: 0
        waitd 100
        bra   common
one:    waitd 200
        clr   DATA                  ; 200 ms: 1
        bra   common

; ---- second 59: no mark ----------------------------------------------------
last:   waitd 200                   ; second 59 begins
        bfe   idle                  ; no next message: the line stays low
        ldi   r7, 1

; ---- pop a message and lay out marks 1-58 ------------------------------------
; r0 = B0 | B1 << 8 is marks 1-16 as it stands. Marks 17-58 go in at the top
; of r3:r2:r1 and move down: 42 marks (parity bits as 0 for now) and 6 zero
; bits fill the 48 bits, so mark 17 ends at r1 bit 0. About 280 slots, so
; the lead-in can follow at once (11 ms at 50 kHz).
get:    pop   r0                    ; B0: marks 1-8
        pop   r5                    ; B1: marks 9-16
        swap  r5
        or    r0, r5
        pop   r5                    ; B2: Z1, Z2, A2 (marks 17-19)
        ori   r5, 8                 ; mark 20 (S) = 1
        ldi   r4, 4
        call  put
        pop   r5                    ; B3: minute (marks 21-27)
        andi  r5, 0x7F              ; mark 28 (P1) = 0 for now
        ldi   r4, 8
        call  put
        pop   r5                    ; B4: hour (marks 29-34)
        andi  r5, 0x3F              ; mark 35 (P2) = 0 for now
        ldi   r4, 7
        call  put
        pop   r5                    ; B5: day (marks 36-41)
        ldi   r4, 6
        call  put
        pop   r5                    ; B6: weekday (marks 42-44)
        ldi   r4, 3
        call  put
        pop   r5                    ; B7: month (marks 45-49)
        ldi   r4, 5
        call  put
        pop   r5                    ; B8: year (marks 50-57), then mark 58
        ldi   r4, 15                ; (P3) = 0 for now and 6 zero bits
        call  put
        cmpi  r7, 0
        bne   par

; after an idle line: the lead-in on the next tick
        setd  0
        waitd 1
        set   DATA                  ; lead-in rises
        waitd 100
        clr   DATA                  ; lead-in 100 ms

; ---- parity bits (K13.14), while the line waits ------------------------------
par:    ldw   r5, 0x07F0            ; marks 21-27: r1 bits 4-10
        and   r5, r1
        call  fold
        swap  r5
        shl   r5
        shl   r5
        shl   r5
        or    r1, r5                ; P1: r1 bit 11
        ldw   r5, 0xF000            ; marks 29-32: r1 bits 12-15
        and   r5, r1
        mov   r4, r2
        andi  r4, 3                 ; marks 33-34: r2 bits 0-1
        xor   r5, r4
        call  fold
        shl   r5
        shl   r5
        or    r2, r5                ; P2: r2 bit 2
        ldw   r5, 0xFFF8            ; marks 36-48: r2 bits 3-15
        and   r5, r2
        ldw   r4, 0x01FF            ; marks 49-57: r3 bits 0-8
        and   r4, r3
        xor   r5, r4
        call  fold
        swap  r5
        shl   r5
        or    r3, r5                ; P3: r3 bit 9
        ldi   r4, 59                ; marks 0-58
        cmpi  r7, 0
        beq   lead

; back to back: mark 0 exactly 1 s after second 59 began
        ldi   r5, 4
s59:    waitd 200                   ; timing: the POPs wait only for the rest of a message whose first byte was in the inbox (the host sends the 9 bytes together); at 2 kHz this wait is late, but the grid catches up before mark 0
        djnz  r5, s59
        waitd 200
        set   DATA                  ; mark 0
        bra   zero

; after the lead-in: mark 0 exactly 2.000 s after its rising edge
lead:   ldi   r5, 9
lw:     waitd 200
        djnz  r5, lw
        waitd 100
        set   DATA                  ; mark 0
        bra   zero

; put: shift the low r4 bits of r5 (LSB first) into the top of r3:r2:r1.
put:    shr   r5
        rcr   r3
        rcr   r2
        rcr   r1
        djnz  r4, put
        ret

; fold: r5 bit 0 = parity of r5, other bits 0. Uses r6.
fold:   mov   r6, r5
        swap  r6
        xor   r5, r6
        mov   r6, r5
        shr   r6
        shr   r6
        shr   r6
        shr   r6
        xor   r5, r6
        mov   r6, r5
        shr   r6
        shr   r6
        xor   r5, r6
        mov   r6, r5
        shr   r6
        xor   r5, r6
        andi  r5, 1
        ret
