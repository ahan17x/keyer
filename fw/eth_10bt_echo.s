; 10BASE-T receive and echo (stage 3b, SEMANTICS 0.12 section 15.9,
; DECISIONS D-092): every frame received with a good FCS is sent back,
; byte for byte, behind a fresh preamble. One thread, tile 0 only: the
; 512-word tile has 15.9, a 256-word tile (SEMANTICS 19) and keyer-s0 do
; not.
; The 802.3 figures used here (preamble, SFD, link pulse interval and
; width, inter-frame gap) are UNVERIFIED against the standard, which could
; not be fetched: docs/FACTS.md E3 to E5, E9 (as in eth_10bt_tx.s).
;
; Pins: TX+ = uio0, TX- = uio1 (pair 0, P and N, driven by the engine and
; driven low between frames); RX = ui3 (firmware pin 11 = 11 + k with
; k = 0: the output of an external comparator on the receive pair, high
; for a positive differential). The engine is half duplex: a frame that
; arrives while an echo is being sent is lost (15.4).
;
; How (15.9 c). The received bytes go straight to program memory through
; the capture engine in group 7, and the replay engine in group 7 feeds
; them back to the transmitter, so no byte passes through a register and
; the firmware does nothing per byte. The host sets up the buffer once,
; before RUN:
;   CAP_CFG  group 7 (byte 0 = 0x07, byte 1 = 0)
;   CAP_BUF  base BUF, length LEN (at most the free words after this
;            program; one word per byte, the FCS included)
;   REP_CFG  group 7 (0x07)
;   REP_BUF  base BUF, length 0 (replay the last capture's count, 14.5)
; A frame longer than LEN bytes is not echoed.
;
; Per frame:
;   SERCFG (forget any partial frame), CAPC ARM, then SERRXT: no byte
;   reaches rx_hold while the capture takes them, so SERRXT completes at
;   the frame's end with the status word (Z = 1). A byte (Z = 0) means part
;   of the frame missed the capture: the frame is drained and dropped.
;   Good frame (rx_cok, status bit 6): wait for the capture's queue to
;   empty (RDS bit 7), keep the inter-frame gap, SERI the preamble and the
;   SFD, CAPC START, wait for the replay (RDS bit 8) and the engine's tail
;   (SERWT). The replay loads each byte while the one before it is on the
;   wire, so the frame leaves with no gap after the SFD.
;   To the host, one byte per frame (PUSHNB, dropped if the outbox is
;   full): 1 echoed, 2 FCS bad, 3 not captured whole. The host reads
;   CR_CTRL for rep_under (never expected: one thread runs, so every other
;   cycle is free for the replay's fetches, 14.1).
;
; Link pulses: while waiting for a frame, a 4-cycle (67 ns at 60 MHz)
; positive pulse on TX every 16 ms (LP_N timeouts of 250 half-bits),
; counted from the last pulse or echo (FACTS E3, E4, unverified). The
; timer stays at one tick per half-bit throughout, since the receiver's
; symbol period is the owner's timer period (15.1).
;
; Clock: 60 MHz only (T = 3 cycles per half-bit). 15.9 b re-centres the
; receive window for odd T; at 40 MHz (T = 2) the window is the old one,
; which this firmware does not rely on, but the link pulse and the test
; are written for 60 MHz.
;
; Registers: r0 status; r1 scratch; r2 0x100 (RDS bit 8); r4 frame missed
; the capture (1) or not (0); r5 link pulse countdown; r7 PULSE_HOLD.

.equ CLK_HZ,     60000000
.equ SYMT,       CLK_HZ / 20000000  ; cycles per half-bit
.assert CLK_HZ == 60000000, "eth_10bt_echo.s: written for 60 MHz (T = 3, SEMANTICS 15.9 b)"
.equ ECHOCFG,    0x1A               ; SERCFG: Manchester | CRC-32 | receiver on | pair 0
.equ LP_STEP,    250                ; half-bits per receive timeout (12.5 us)
.equ LP_N,       CLK_HZ / 1000 * 16 / SYMT / LP_STEP   ; 1280 timeouts = 16 ms
.equ IFG,        192                ; half-bits: 96 bit times after the received frame
.equ PULSE_HOLD, 1                  ; the pulse lasts 4 cycles at 60 MHz
.equ TXP, uio0
.equ TXN, uio1

init:   clr   TXP                   ; both low: zero differential
        clr   TXN
        oen   TXP
        oen   TXN
        ldi   r1, SYMT
        sett  r1                    ; NOW counts half-bits: the engine's symbol period
        ldi   r7, PULSE_HOLD
        ldw   r2, 0x100
lpinit: ldw   r5, LP_N
arm:    ldi   r1, ECHOCFG
        sercfg r1                   ; thread 0 owns the engine; receiver in HUNT
        ldi   r4, 0
        ldi   r1, 1
        capc  r1                    ; ARM: the next frame goes to memory
wait:   setd  LP_STEP
rx:     serrxt r0                   ; frame end (Z = 1), a byte (Z = 0), or timeout (C = 1)
        bcs   tick
        beq   fend
        ldi   r4, 1                 ; a byte in rx_hold: the frame missed the capture
        bra   rx                    ; drain until its end (deadline unchanged)

tick:   djnz  r5, wait
        set   TXP                   ; link pulse: TX+ high, TX- stays low
        outr  TXP, r7
        clr   TXP
        ldw   r5, LP_N              ; not arm: its SERCFG would drop a frame being received
        bra   wait

fend:   rds   r1                    ; capture active: its queue is still draining
        andi  r1, 0x80
        bne   fend
        ldi   r1, 3
        mov   r3, r4
        bne   report                ; not captured whole
        ldi   r1, 2
        mov   r3, r0
        andi  r3, 0x40              ; rx_cok: the FCS residual
        beq   report
        setd  IFG
        waitd 0                     ; 96 bit times after the received frame
        seri  0x55
        seri  0x55
        seri  0x55
        seri  0x55
        seri  0x55
        seri  0x55
        seri  0x55                  ; preamble
        seri  0xD5                  ; SFD: in the holding register now
        ldi   r1, 4
        capc  r1                    ; START: the replay feeds the frame behind the SFD
rwait:  rds   r1
        and   r1, r2                ; replay active
        bne   rwait
        serwt                       ; the FCS bytes went out as data; then the tail
        ldi   r1, 1
report: pushnb r1
        bra   lpinit
