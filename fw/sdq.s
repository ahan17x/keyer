; sdq.s -- SDQ host (bus master) for TI's single-wire battery ID parts
; (bq2022A, bq2023, bq26100), protocol 43.
;
; What it does: for each frame from the host it sends an SDQ reset, samples
; the slave's presence pulse, writes W bytes and reads R bytes, all LSB
; first, then answers P (1 = presence seen) and the R bytes read.
;
; Pins: uio4 (pin 4) only, open-drain with an external pull-up [K43.2].
;   `OD 4` is the first instruction; the line is never driven high, only
;   pulled low (CLR) or released (SET). No other pin is touched.
;
; Host interface (thread 0 only; thread 1 is never started):
;   inbox  : W, R, w1 .. wW      W = 1..8 bytes to write, R = 0..8 to read
;   outbox : P, r1 .. rR         P = 1 if a presence pulse was seen, else 0
;   Frames are taken one after another. The W write bytes are popped
;   before the reset starts (a 64-bit register chain r4..r7 holds them),
;   so no inbox wait sits inside the timed part of a frame; the answer is
;   pushed after the frame's last slot, so no outbox wait does either.
;
; Wire timing (1 us timer tick, TICK = CLK_HZ / 1 MHz cycles):
;   reset low 600 us [K43.3, K43.4]; release; presence sampled 68 us after
;   the release [K43.11]; first slot 500 us after the release [K43.5];
;   slot period 100 us [K43.9, K43.10] within the frame (also across byte
;   boundaries and from the last write slot to the first read slot);
;   write 1: low 6 us [K43.6]; write 0: low 75 us [K43.7];
;   read: low 6 us [K43.8], line sampled 14 us after the falling edge
;   [K43.12, K43.14], low = 0; bits LSB first [K43.1, K43.15].
;   High time before every falling edge in a frame: 25 us (or more).
;   After the last slot the firmware waits to the end of that slot's
;   100 us before anything else, so the next reset falls >= 25 us after.
;   With no slave: P = 0 and every read byte is 0xFF.
;
; Limits: CLK_HZ must be a whole number of MHz, at least 2 MHz (checked by
;   .assert). W outside 1..8 or R outside 0..8 are not supported (W = 0
;   writes nothing). Frame length: about 1.1 ms + 0.8 ms per byte (W + R)
;   from the reset, plus the popping of the frame's bytes before it.
;   Size: 81 words at every clock.
;
; Facts relied on (TASK.md): K43.1 K43.2 K43.3 K43.4 K43.5 K43.6 K43.7
;   K43.8 K43.9 K43.10 K43.11 K43.12 K43.14 K43.15 (K43.19-21 for the
;   decoder's view: low over 50 us = 0, over 120 us = Break).
;
; Registers: r0 W (then the read byte counter), r1 load counter, then P,
;   r2 bit counter / scratch, r3 R, r4..r7 the 64-bit byte chain
;   (r4 bit 0 is the next bit out; read bits enter at r7 bit 15).

        .equ CLK_HZ, 60000000
        .assert CLK_HZ % 1000000 == 0, "CLK_HZ must be a whole number of MHz"
        .assert CLK_HZ >= 2000000, "CLK_HZ must be at least 2 MHz"
        .equ TICK, CLK_HZ / 1000000     ; cycles per 1 us timer tick

        .equ SDQ, 4                     ; uio4

        .equ T_RST, 600                 ; reset low, us (480 <= t < 960)
        .equ T_PRES, 68                 ; presence sample after release, us
        .equ T_FIRST, 500               ; release to first slot, us (>= 480)
        .equ T_SLOT, 100                ; slot period, us (65..120)
        .equ T_LO1, 6                   ; write-1 / read strobe low, us (1..13)
        .equ T_LO0, 75                  ; write-0 low, us (60..110)
        .equ T_SAMP, 14                 ; read sample after the fall, us (13..15)
        .equ T_GAP, T_SLOT - T_LO0      ; 25: from T+75 to the next slot

        .assert T_RST == 600, "reset is three WAITD 200"
        .assert T_FIRST - T_GAP - T_PRES == 407, "first-slot wait is WAITD 200 + WAITD 207"

start:  OD    SDQ                       ; open-drain first: releases, never drives high

; ---- next frame: W, R, then the W bytes into the chain (untimed) ----
frame:  POP   r0                        ; W
        POP   r3                        ; R
        LDI   r1, 8                     ; eight byte positions in the chain
load:   CALL  shift8                    ; chain >>= 8 (r2 = 0 after)
        MOV   r2, r1
        ADD   r2, r0                    ; insert iff (8 - r1) < W, i.e. r1 + W >= 9
        CMPI  r2, 9
        BCS   noins
        POP   r2                        ; next write byte, enters at the top
        SWAP  r2
        OR    r7, r2
noins:  DJNZ  r1, load                  ; after 8 rounds w1 is in r4[7:0]

; ---- reset and presence ----
        LDW   r2, TICK
        SETT  r2                        ; restart the tick grid: NOW = DEADLINE = 0
        CLR   SDQ                       ; reset falls
        WAITD 200
        WAITD 200
        WAITD 200                       ; 600 us
        SET   SDQ                       ; release
        WAITD T_PRES                    ; 68 us after the release
        LDI   r1, 0
        RDC   SDQ                       ; C = line (0 while the slave's presence holds it)
        RCL   r1
        XORI  r1, 1                     ; r1 = P
        WAITD 200
        WAITD T_FIRST - T_GAP - T_PRES - 200   ; release + 475 us
        MOV   r0, r0
        BEQ   rd                        ; W = 0: no write slots

; ---- write slots: chain bits out, LSB first ----
wbyte:  LDI   r2, 8
wbit:   SHR   r7
        RCR   r6
        RCR   r5
        RCR   r4                        ; C = next bit
        WAITD T_GAP                     ; slot start T
        CLR   SDQ
        WAITD T_LO1                     ; T + 6
        WRC   SDQ                       ; 1: release now; 0: stay low
        WAITD T_LO0 - T_LO1             ; T + 75
        SET   SDQ                       ; end of a 0
        DJNZ  r2, wbit
        DEC   r0
        BNE   wbyte                     ; bound 8

; ---- read slots: bits into the chain at r7 bit 15 ----
rd:     MOV   r0, r3
        BEQ   rdone                     ; R = 0
rbyte:  LDI   r2, 8
rbit:   WAITD T_GAP                     ; slot start T
        CLR   SDQ
        WAITD T_LO1                     ; T + 6
        SET   SDQ                       ; release the strobe
        WAITD T_SAMP - T_LO1            ; T + 14
        RDC   SDQ                       ; low = 0, high = 1
        RCR   r7
        RCR   r6
        RCR   r5
        RCR   r4
        WAITD T_LO0 - T_SAMP            ; T + 75, same phase as a write slot
        DJNZ  r2, rbit
        DEC   r0
        BNE   rbyte                     ; bound 8
rdone:  WAITD T_GAP                     ; end of the last slot (T + 100)

; ---- answer: P, then the R bytes (untimed) ----
        PUSH  r1                        ; P
        LDI   r0, 8
        SUB   r0, r3                    ; 8 - R chain bytes above the read bits
        BEQ   outb
pre:    CALL  shift8
        DJNZ  r0, pre
outb:   MOV   r3, r3
        BEQ   frame
ob:     PUSH  r4                        ; next read byte (low 8 bits)
        CALL  shift8
        DJNZ  r3, ob
        JMP   frame

; chain r7:r6:r5:r4 >>= 8, zeros in at the top; uses r2
shift8: LDI   r2, 8
s8:     SHR   r7
        RCR   r6
        RCR   r5
        RCR   r4
        DJNZ  r2, s8
        RET
