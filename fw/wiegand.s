; wiegand.s: Keyer as a Wiegand card reader (protocol 5), thread 0.
;
; What it does
;   Takes frames from the host and sends them on the two Wiegand lines,
;   one low pulse per bit: a 0 pulses DATA0, a 1 pulses DATA1 (K5.2). Both
;   lines rest high between bits and between frames (K5.1). Pulse width is
;   40 us and the pulse start-to-start interval 2 ms, HID's defaults (K5.5),
;   inside HID's 30-50 us and 1.8-2.2 ms (K5.3, K5.4). The bits are sent
;   exactly as given; the firmware computes no parity (K5.7: the host gives
;   the 26-bit H10301 parity bits itself).
;
; Pins
;   DATA0 = uio4, DATA1 = uio5, both open drain (K5.6): CLR pulls the line
;   low, SET releases it; the core never drives either line high, the
;   pull-ups make the high. No other pin is touched.
;
; Host interface (thread 0)
;   Inbox, per frame: N (1..64, the bit count), then ceil(N/8) data bytes.
;   The first bit sent is bit 7 of the first data byte, then bit 6, ...;
;   the unused low bits of the last byte are filler and are not sent.
;   The whole frame is popped before its first pulse, so a slow host can
;   only lengthen the gap before a frame, never an interval inside one.
;   Outbox: N is pushed one tick (40 us) after the frame's last pulse has
;   ended, about 10 ms before the next frame's first pulse.
;   Runs forever.
;
; Timing
;   Timer tick = 40 us = CLK_HZ / 25000 cycles (2400 at 60 MHz, 2000 at
;   50 MHz). Pulse = 1 tick, bit-to-bit = 50 ticks (both exact, the CLR and
;   SET each come one slot after their WAITD). Between frames: the gap from
;   the last pulse's end to the next frame's first pulse is at least
;   GAP_US (10.12 ms, just above the 10 ms the task asks; sigrok's 4 ms
;   frame end is well clear) plus the time the host takes to supply the next frame.
;
; Limits
;   N must be 1..64 (N = 0 or N > 64 is not checked). CLK_HZ must give a
;   tick of at most 65535 cycles (CLK_HZ <= 1.6 GHz) and be a multiple of
;   25 kHz for an exact 40 us pulse (else the tick rounds down by < 1 cycle).
;
; TASK.md facts relied on: K5.1, K5.2, K5.3, K5.4, K5.5, K5.6, K5.7.

        .equ CLK_HZ, 60000000

        .equ DATA0, uio4
        .equ DATA1, uio5

        .equ PULSE_US, 40           ; K5.5 (HID default width, within K5.3)
        .equ BIT_US, 2000           ; K5.5 (HID default interval, within K5.4)
        .equ GAP_US, 10120          ; >= 10 ms between frames (task timing rule)

        .equ TICK, CLK_HZ / (1000000 / PULSE_US)   ; cycles per 40 us tick
        .equ BIT_TICKS, BIT_US / PULSE_US           ; 50
        .equ GAP_TICKS, GAP_US / PULSE_US           ; 253
        ; after a frame: 1 tick to the push, then POST_TICKS; the next
        ; frame's lead-in (SETT to first pulse) is BIT_TICKS - 1 ticks
        .equ POST_TICKS, GAP_TICKS - 1 - (BIT_TICKS - 1)

        .assert TICK >= 16, "clock too slow for a 40 us tick"
        .assert TICK <= 65535, "clock too fast for a 16-bit tick period"
        .assert BIT_TICKS - 1 <= 255, "bit interval beyond one WAITD"
        .assert POST_TICKS <= 255, "gap beyond one WAITD"
        .assert POST_TICKS >= 1, "gap shorter than the lead-in"

; registers: r0..r3 the frame bits, MSB of r0 first (r0:r1:r2:r3 shift as
; one 64-bit word); r4 = N; r5 = bits left; r6 = scratch; r7 = TICK

start:
        od      DATA0               ; open drain, released (line stays high)
        od      DATA1
        ldw     r7, TICK

frame:
        pop     r4                  ; N
        pop     r0                  ; byte 0 -> r0[15:8]
        swap    r0
        cmpi    r4, 9
        blo     go
        pop     r6                  ; byte 1 -> r0[7:0]
        or      r0, r6
        cmpi    r4, 17
        blo     go
        pop     r1                  ; byte 2 -> r1[15:8]
        swap    r1
        cmpi    r4, 25
        blo     go
        pop     r6                  ; byte 3 -> r1[7:0]
        or      r1, r6
        cmpi    r4, 33
        blo     go
        pop     r2                  ; byte 4 -> r2[15:8]
        swap    r2
        cmpi    r4, 41
        blo     go
        pop     r6                  ; byte 5 -> r2[7:0]
        or      r2, r6
        cmpi    r4, 49
        blo     go
        pop     r3                  ; byte 6 -> r3[15:8]
        swap    r3
        cmpi    r4, 57
        blo     go
        pop     r6                  ; byte 7 -> r3[7:0]
        or      r3, r6

go:
        mov     r5, r4
        sett    r7                  ; tick grid starts here; first pulse in BIT_TICKS-1 ticks

bit:
        shl     r3                  ; C = next bit (MSB of r0)
        rcl     r2
        rcl     r1
        rcl     r0
        bcs     one
        waitd   BIT_TICKS - 1       ; pulse start on the grid
        clr     DATA0               ; falling edge, one slot after the tick
        waitd   1
        set     DATA0               ; rising edge, exactly one tick later
        bra     next
one:
        waitd   BIT_TICKS - 1
        clr     DATA1
        waitd   1
        set     DATA1
next:
        djnz    r5, bit             ; bound 64

        sett    r7                  ; one tick after the last pulse's end,
        waitd   1
        push    r4                  ; report N (lands well clear of the edge)
        sett    r7                  ; re-anchor: PUSH may wait for the host
        waitd   POST_TICKS          ; inter-frame gap (lead-in adds BIT_TICKS-1)
        jmp     frame
