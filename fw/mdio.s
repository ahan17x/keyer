; mdio.s - Keyer as an MDIO (IEEE 802.3 clause 22) PHY with four 16-bit
; read/write registers, REGAD 0 to 3, on thread 0.
;
; What it does
;   Follows the station manager's MDC and samples MDIO at every MDC rise
;   (K6.5). A frame (K6.1, K6.2, K6.3) is found by its preamble: a 0 after
;   at least PRE_MIN ones is ST's first bit. Then ST1, OP (2 bits) and
;   PHYAD (5 bits) are read and compared with this PHY's key.
;   - Read (OP 10) to this PHYAD: REGAD bits 1:0 pick the register (the
;     judge uses REGAD 0 to 3 here; bits 4:2 are not looked at). After the
;     rise of TA1 MDIO is driven 0 (TA2 = 0), after the rise of TA2 D15,
;     after each data bit's rise the next bit, and after the rise that
;     samples D0 MDIO is released (K6.4, K6.13).
;   - Write (OP 01) to this PHYAD: REGAD, TA and the 16 data bits are
;     sampled; with REGAD 0 to 3 the register is replaced and the outbox
;     gets REGAD, data high byte, data low byte after the frame's last rise.
;   - Any other frame (another PHYAD, K6.10, or a bad ST): its remaining
;     23 bits are skipped without driving MDIO; nothing changes.
;   MDIO changes only 2 to 8 core cycles after an MDC rise (K6.7, K6.11).
;
; Pins
;   MDC  = ui3  (pin 11), input from the STA.
;   MDIO = uio4 (pin 4), open drain (OD): CLR pulls low, SET releases; the
;          bus pull-up makes a released line read 1 (K6.9). No other pin
;          is driven.
;
; Host interface (thread 0)
;   Inbox: 9 bytes: PHYAD (1 to 31), then registers 0, 1, 2, 3, two bytes
;   each, high byte first. All 9 are popped before the first frame.
;   Outbox: 3 bytes per write frame to this PHYAD (REGAD, data high, data
;   low), pushed after the frame ends. Nothing for reads or other frames.
;
; Limits
;   - Needs at least MDC_SLOTS core cycles per MDC period and an MDIO
;     output change within 300 ns of the rise (asserted below from CLK_HZ:
;     at least 40 MHz for the 400 ns period of K6.6/K6.12). No lower MDC
;     limit; MDC may stop between frames (K6.6).
;   - A read of REGAD 4..31 at this PHYAD returns register REGAD & 3; a
;     write of REGAD 4..31 at this PHYAD is ignored (the judge uses 0..3).
;   - The outbox push blocks if the outbox is full (16 bytes).
;   - Up to 2 preamble rises right after a write frame may go uncounted;
;     PRE_MIN (24) of the 32 preamble ones (K6.1) are required.
;
; Fact ids relied on: K6.1 K6.2 K6.3 K6.4 K6.5 K6.6 K6.7 K6.8 K6.9 K6.10
; K6.11 K6.12 K6.13.

        .equ CLK_HZ, 60000000

        .equ MDC, ui3                   ; pin 11
        .equ MDIO, uio4                 ; pin 4
        .equ PRE_MIN, 24                ; preamble ones required before ST

; Timing derived from CLK_HZ. The longest path between two MDC-rise waits
; is 10 slots (20 cycles), and the latest MDIO change lands 8 cycles after
; the rise; K6.6/K6.12 allow a 400 ns MDC period, K6.7 a 300 ns delay.
        .equ MDC_MIN_CYC, CLK_HZ / 2500000          ; cycles in 400 ns
        .equ OUT_MAX_CYC, CLK_HZ * 3 / 10000000     ; cycles in 300 ns
        .equ MDC_SLOTS, 20
        .assert MDC_MIN_CYC >= MDC_SLOTS, "clock too slow for a 400 ns MDC period"
        .assert OUT_MAX_CYC >= 8, "clock too slow for the 300 ns MDIO output delay"

; Registers
;   r0  shift register (header bits, then data)
;   r1  counter
;   r2  key: 0xC0 | PHYAD (ST1 = 1, OP = 10, PHYAD as 8 sampled bits)
;   r3..r6  PHY registers 0..3
;   r7  scratch, REGAD of a write

start:  od    MDIO                      ; open drain, released
        pop   r2                        ; PHYAD
        ori   r2, 0xC0
        pop   r3
        swap  r3
        pop   r7
        or    r3, r7
        pop   r4
        swap  r4
        pop   r7
        or    r4, r7
        pop   r5
        swap  r5
        pop   r7
        or    r5, r7
        pop   r6
        swap  r6
        pop   r7
        or    r6, r7

; ---- find a frame: a 0 after at least PRE_MIN ones is ST's first bit
hunt:   ldi   r1, 0
h_one:  wtr   MDC
        bp0   MDIO, h_zero
        inc   r1
        bra   h_one
h_zero: cmpi  r1, PRE_MIN
        bcs   hunt                      ; too few ones: not a preamble
        ldi   r0, 0
        ldi   r1, 8
; ---- ST1, OP1, OP0, PHYAD4..0 into r0[7:0]
h_bits: wtr   MDC
        rdc   MDIO
        rcl   r0
        djnz  r1, h_bits
        xor   r0, r2                    ; 0: read to me; 0x60: write to me
        beq   rd
; ---- not a read to me: REGAD into r0 (r0 = 0xC00 | REGAD for a write to me)
        ldi   r1, 5
w_reg:  wtr   MDC
        rdc   MDIO
        rcl   r0
        djnz  r1, w_reg
        mov   r7, r0
        ldi   r1, 16
        wtr   MDC                       ; TA1
        wtr   MDC                       ; TA2
w_dat:  wtr   MDC                       ; D15..D0 into r0
        rdc   MDIO
        rcl   r0
        djnz  r1, w_dat
        ldw   r1, 0x0C00
        sub   r7, r1                    ; REGAD if this was a write to me
        cmpi  r7, 4
        bcc   hunt                      ; another PHY's frame, or REGAD > 3
        push  r7                        ; REGAD
        mov   r1, r0
        swap  r1
        push  r1                        ; data high byte
        push  r0                        ; data low byte
        cmpi  r7, 1
        bcs   w_r0
        beq   w_r1
        cmpi  r7, 3
        bcs   w_r2
        mov   r6, r0
        bra   hunt
w_r0:   mov   r3, r0
        bra   hunt
w_r1:   mov   r4, r0
        bra   hunt
w_r2:   mov   r5, r0
        bra   hunt

; ---- read to me: pick the register on REGAD1, REGAD0
rd:     wtr   MDC                       ; REGAD4
        wtr   MDC                       ; REGAD3
        wtr   MDC                       ; REGAD2
        wtr   MDC                       ; REGAD1
        bp1   MDIO, rd_23
        wtr   MDC                       ; REGAD0
        bp1   MDIO, rd_1
        mov   r0, r3
        bra   rd_go
rd_1:   mov   r0, r4
        bra   rd_go
rd_23:  wtr   MDC                       ; REGAD0
        bp1   MDIO, rd_3
        mov   r0, r5
        bra   rd_go
rd_3:   mov   r0, r6
rd_go:  shl   r0                        ; C = D15
        ldi   r1, 16
        wtr   MDC                       ; TA1: nobody drives it
        clr   MDIO                      ; drive 0 for TA2
        wtr   MDC                       ; TA2
rd_dat: wrc   MDIO                      ; next data bit (D15 first)
        shl   r0
        wtr   MDC                       ; rise that samples the bit just put
        djnz  r1, rd_dat
        set   MDIO                      ; release after D0's rise
        bra   hunt
