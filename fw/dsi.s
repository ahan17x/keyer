; dsi.s -- DSI (Tridonic Digital Serial Interface) control unit, transmit only.
;
; What it does: every byte the host writes to thread 0's inbox is a dim level
;   (0x00-0xFF, K26.1) and is sent, in order, as one DSI frame on uo5:
;   start bit high 1 T, 8 data bits MSB first Manchester (1 = high then low,
;   0 = low then high, 1 T each half), 4 stop bits low, then idle low
;   (K26.2-K26.6, K26.9). T = CLK_HZ / 1200 cycles (833.33 us).
; Pins: uo5 (pin 21), push-pull output, high = logical 1, idle low (K26.2).
;   Never written before the first start bit: the line stays low from reset.
; Timing (all from one thread-0 timer of period T, edges on its tick grid):
;   - first start edge at tick 7 (7 T = 5.83 ms after cycle 0; 5-10 ms rule);
;   - start edge to start edge 28 T (23.33 ms) while bytes are waiting
;     (K26.8: >= 22.5 ms; sheet ceiling 25 ms); 28 T = 22.5 ms + 0.83 ms margin,
;     which also holds at CLK_HZ = 250000 (T = 208 cycles, 28 T = 23.30 ms);
;   - if the inbox is empty when the next frame is due, the thread blocks on
;     POP and restarts the timer when a byte arrives: the frame starts at once
;     (the gap is then longer than 28 T) and the tick grid follows that start.
; Host interface: INBOX0 (reg 0x06) = dim levels, one frame each. Outbox not
;   used. Thread 1 not used (free). Run thread 0 from PC 0.
; Limits: no receive, no collision/feedback; one byte = one frame, no repeat.
;   Needs CLK_HZ / 1200 < 65536 (CLK_HZ up to 78.6 MHz).
; Fact ids relied on: K26.1, K26.2, K26.3-K26.6, K26.8, K26.9, K26.12
;   (first edge >= 5 ms after cycle 0), K26.14 (judge timing).
;
; Registers: r0 data bits (byte << 8), r4 inverted data bits, r1 T in cycles,
;   r2 bit counter.

        .equ CLK_HZ, 60000000
        .equ T_CYC, CLK_HZ / 1200          ; one transmission bit, in cycles
        .equ FIRST, 7                      ; T before the first start edge
        .equ FRAME, 17                     ; start + 16 Manchester halves
        .equ PERIOD, 28                    ; T from start edge to start edge
        .equ DSI, 21                       ; uo5

        .assert T_CYC < 65536, "T does not fit the 16-bit timer"
        .assert T_CYC * PERIOD * 1000 / CLK_HZ >= 23, "frame period under 23 ms"

        .org 0
reset:  LDW r1, T_CYC
        SETT r1                            ; NOW = DEADLINE = 0, tick every T
        SETD FIRST                         ; first start at tick 7

next:   POPT r0                            ; byte, or give up at the deadline
        BCS late
        WAITD 0                            ; until the start tick; timing: POPT gives up at this same deadline, so the wait before it never makes this start late
        SET DSI                            ; start bit: high
        BRA frame
late:   POP r0                             ; idle: wait for a byte
        SETT r1                            ; restart the grid at this start
        SET DSI                            ; start bit: high

frame:  SWAP r0                            ; data in bits 15:8, MSB first
        MOV r4, r0
        NOT r4                             ; inverted bits: second halves
        LDI r2, 8
bit:    SHL r0                             ; C = data bit
        WAITD 1
        WRC DSI                            ; first half = bit
        SHL r4                             ; C = not bit
        WAITD 1
        WRC DSI                            ; second half = not bit
        DJNZ r2, bit
        WAITD 1                            ; end of the 17th T
        CLR DSI                            ; stop bits and idle: low
        SETD PERIOD - FRAME                ; next start 28 T after this one
        BRA next
