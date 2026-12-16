.equ CLK_HZ, 60000000
; tlc5620.s: controller for the serial interface of a TI TLC5620 quad
; 8-bit DAC (TASK.md task 9). Thread 0 only; thread 1 is never started.
;
; What it does. For each DAC write the host queues, it shifts the 11-bit
; command word A1 A0 RNG D7..D0 out MSB first (K9.1), one bit per CLK
; pulse with LOAD high (K9.2), pulses LOAD low to latch it (K9.3, K9.8,
; K9.9) and, when the header's U bit is set, then pulses LDAC low to update
; all four outputs (K9.4, K9.9, K9.10). DAC select and range come from the
; header as given (K9.5, K9.6).
;
; Pins (all push-pull outputs):
;   CLK  uo5 (pin 21)   idle low
;   DATA uo6 (pin 22)   idle: the last bit sent
;   LOAD uo7 (pin 23)   idle high
;   LDAC uio4 (pin 4)   idle high, driven (SET then OEN at reset, so it never
;                       leaves the pull-up's high level)
; No other pin is touched.
;
; Host interface (thread 0):
;   inbox:  two bytes per write: header (bit 1 A1, bit 0 A0, bit 2 RNG,
;           bit 3 U = pulse LDAC after this write; bits 7:4 ignored), then
;           the code D7..D0.
;   outbox: the header byte, unchanged, once per write, pushed after the
;           write's last edge (LOAD rising, or LDAC rising when U = 1).
;
; Timing. T = CLK_HZ / 250000 cycles (4 us). The timer runs at T/2
; (HALF_T cycles a tick) and every edge is the second instruction after a
; WAITD, so all edges sit at the same offset from a tick and every duration
; is an exact multiple of T/2 (at 60 and 50 MHz; with an odd HALF_T the
; slot grid adds at most 1 cycle):
;   bit i: CLK rises at s + 2iT, falls at s + (2i+1)T (125 kHz, K9.11).
;          DATA changes one slot (2 cycles) before each rise, so it holds
;          bit i over the whole high phase and is T - 2 cycles after the
;          previous fall and T + 2 before the next (K9.7: needs T/2).
;   LOAD falls T after the 11th CLK fall and rises T later (K9.8, K9.9).
;   U = 1: LDAC falls T after LOAD rises and rises T later (K9.9, K9.10).
;   Exactly 11 CLK pulses a write; no CLK edge while LOAD or LDAC is low
;   (K9.13: the decoder sees the 11 bits before each LOAD fall).
;   Gaps: when the next write's two bytes are already in the inbox, its
;   first CLK rise is 1.5 T after the previous write's last edge. Otherwise
;   the firmware waits for the bytes and restarts the timer: the first rise
;   is T after the code byte is taken (at most about T + 64 + 50 cycles
;   after the header is queued; LOAD and LDAC are high for at least T
;   before it).
;
; Limits. CLK_HZ must be a multiple of 500 kHz with 64 <= HALF_T <= 65535
; (32 MHz and up; asserted below; the fast path is 31 slots in one tick). The
; echo PUSH blocks if the host lets the outbox fill (16 bytes); if that
; makes the firmware late for the 1.5 T gap it restarts the timer instead
; of compressing edges. The header's bits 7:4 are ignored.
;
; TASK.md facts relied on: K9.1, K9.2, K9.3, K9.4, K9.5, K9.6, K9.7, K9.8,
; K9.9, K9.10, K9.11, K9.13.

.equ HALF_T, CLK_HZ / 500000            ; T/2 in cycles (120 at 60 MHz, 100 at 50 MHz)
.assert HALF_T >= 64, "the fast path needs 31 slots inside one T/2 tick"
.assert HALF_T <= 65535, "CLK_HZ too high for the 16-bit timer"
.assert HALF_T * 500000 == CLK_HZ, "CLK_HZ must be a multiple of 500 kHz"

.equ CLK,  uo5
.equ DATA, uo6
.equ LOAD, uo7
.equ LDAC, uio4

; registers: r1 header, r2 code, r3 command word (left-justified),
;            r4 bit count, r5 scratch, r6 timer lag, r7 HALF_T

start:  set   LDAC                      ; output register high first ...
        oen   LDAC                      ; ... then drive it: no low glitch
        set   LOAD                      ; LOAD idle high (0 at reset)
        clr   CLK
        ldw   r7, HALF_T

idle:   pop   r1                        ; header (blocks while idle)
half:   pop   r2                        ; code
        call  build
        sett  r7                        ; restart: tick 2 (first CLK rise) is T from here
send:   ldi   r4, 11
bit:    shl   r3                        ; C = next bit, A1 first
        waitd 2
        wrc   DATA                      ; DATA = bit, 2 cycles before the rise
        set   CLK                       ; CLK rises
        waitd 2
        nop                             ; same offset from the tick as the rise
        clr   CLK                       ; CLK falls: the DAC samples DATA
        djnz  r4, bit                   ; bound 11

        waitd 2
        nop
        clr   LOAD                      ; LOAD falls T after the 11th fall
        waitd 2
        nop
        set   LOAD                      ; LOAD rises T later
        mov   r5, r1
        andi  r5, 8                     ; U?
        beq   echo
        waitd 2
        nop
        clr   LDAC                      ; LDAC falls T after LOAD rises
        waitd 2
        nop
        set   LDAC                      ; and rises T later

echo:   push  r1                        ; echo the header after the last edge
        popnb r1                        ; next write already queued?
        bcc   idle                      ; no: wait for it, then restart the timer
        popnb r2
        bcc   half                      ; header only: wait for the code
        call  build
        rdt   r6                        ; half ticks since the last edge's tick
        cmpi  r6, 2
        bcc   late                      ; 2 or more (PUSH blocked): restart the timer
        waitd 1                         ; timing: waits on PUSH (outbox full only if the host does not drain it); the RDT check above sends a late path to SETT
        bra   send                      ; first rise 3 half ticks (1.5 T) after the last edge
late:   sett  r7
        bra   send

; build: r3 = {A1, A0, RNG, D7..D0, 00000} from header r1 and code r2.
build:  mov   r3, r1
        andi  r3, 3                     ; A1 A0
        shl   r3                        ; A1 A0 0
        mov   r5, r1
        andi  r5, 4                     ; RNG at bit 2
        shr   r5
        shr   r5                        ; RNG at bit 0
        or    r3, r5                    ; A1 A0 RNG
        swap  r3                        ; to bits 10:8
        or    r3, r2                    ; A1 A0 RNG D7..D0 in bits 10:0
        shl   r3
        shl   r3
        shl   r3
        shl   r3
        shl   r3                        ; bit 10 to bit 15
        ret
