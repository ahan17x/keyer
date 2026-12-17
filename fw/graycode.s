.equ CLK_HZ, 60000000
; graycode.s: Keyer plays a quadrature rotary encoder (protocol 34, graycode).
;
; What it does: thread 0 takes moves from its inbox and steps the two
; encoder lines A and B through the 2-bit Gray code, one step every
; T = CLK_HZ / 100000 cycles (10 us: 600 cycles at 60 MHz, 500 at 50 MHz).
; Positions p = 0..3 are (A, B) = (0,0), (1,0), (1,1), (0,1) (K34.1);
; forward (+) goes p -> p + 1, so A leads B and the decoder counts up
; (K34.6, K34.9); back (-) goes p -> p - 1. Each step changes one line only.
;
; Pins: A = uo5 (pin 21), B = uo6 (pin 22). Both are 0 at reset (position 0,
; the decoder's start, K34.12) and are only ever driven to 1 by a step.
; uo7 is never written (stays 0); uio4-7 are never touched (stay inputs).
;
; Host interface (thread 0): inbox bytes are moves, signed 8-bit two's
; complement: +n = n steps forward, -n = n steps back (0x80 = -128),
; 0 = nothing; played in order. Outbox: unused.
;
; Timing: a byte popped after a rest (inbox empty, shaft still) restarts the
; timer (SETT T), so the first step comes one tick (T) after the pop, i.e.
; T plus a few slots after the byte is queued (rule 4: 0 to 2 T). While a
; message plays, the next move is fetched with POPNB between steps and the
; timer keeps running, so every state lasts exactly T cycles across move
; boundaries (rules 2, 3). The edge is the OUTR right after WAITD 1 behind
; a branch that costs one slot on both paths, so its latency is constant.
;
; Limits: CLK_HZ must be a multiple of 100000 with T <= 65535 (CLK_HZ up to
; 6.5 GHz, far beyond the part); zero moves cost 5 slots each between steps
; (16 of them, a full inbox, is 80 slots, well inside T). Position is kept
; mod 4 only (the host counts).
;
; Facts relied on: K34.1 (code table), K34.2/K34.3 (quadrature, one line per
; state), K34.5 (25 kHz per line is under 100 kHz), K34.6 and K34.9 (A leads
; B counts +1 with d0 = A, d1 = B), K34.12 (start level 0,0 = position 0).

.equ A_PIN, 21
.equ B_PIN, 22
.equ T, CLK_HZ / 100000

; r0 move byte, r1 position (0..3), r2 direction (+1 or 0xFFFF),
; r3 steps left, r4 new A, r5 new B, r6 current A, r7 T
start:
        CLR     A_PIN           ; writing 0 is no edge
        CLR     B_PIN
        LDI     r1, 0
        LDI     r6, 0
        LDW     r7, T
rest:
        POP     r0              ; shaft still until a move arrives
        SETT    r7              ; start the timing afresh: first step one T on
move:
        CMPI    r0, 0
        BEQ     next            ; 0: nothing
        LDI     r2, 1
        CMPI    r0, 128         ; C = byte < 128: forward
        BCS     count
        NEG     r0              ; back: n = 256 - byte (0x80 -> 128)
        ANDI    r0, 255
        LDI     r2, 0
        DEC     r2              ; r2 = -1
count:
        MOV     r3, r0
step:
        ADD     r1, r2          ; next position mod 4
        ANDI    r1, 3
        MOV     r5, r1
        SHR     r5              ; B = p bit 1
        MOV     r4, r1
        ANDI    r4, 1
        XOR     r4, r5          ; A = p bit 0 xor p bit 1
        CMP     r4, r6          ; Z = A unchanged, so B is the line that moves
        WAITD   1
        BEQ     do_b
        OUTR    A_PIN, r4       ; edge on A (slot 2 after the tick)
        BRA     stepped
do_b:
        OUTR    B_PIN, r5       ; edge on B (slot 2 after the tick)
stepped:
        MOV     r6, r4
        DJNZ    r3, step
next:
        POPNB   r0              ; next move of the same message, if queued
        BCS     move            ; bound 16
        BRA     rest
