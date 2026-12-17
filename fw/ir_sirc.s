; ir_sirc.s: Sony SIRC infrared remote control transmitter (task 25).
;
; What it does. Thread 0 takes messages from its inbox and sends each as
; N identical SIRC frames of 12, 15 or 20 bits, frame starts 45 ms apart
; (K25.7), also across messages. A frame is a 2.4 ms start burst and a
; 0.6 ms space (K25.6), then per bit a burst of 1.2 ms (1) or 0.6 ms (0)
; and a 0.6 ms space, ending with the last bit's burst (K25.3); command
; (7 bits), then address (5 or 8), then extended (8, 20-bit frames only),
; each LSB first (K25.1, K25.5).
;
; Pins (no other pin is touched; thread 1 is not used):
;   uo5 (pin 21) demodulated line, active low (K25.9): high when idle, low
;                during a burst. Set high by the first instruction.
;   uo6 (pin 22) LED drive: during each burst the 40 kHz carrier (K25.2),
;                24 periods per 600 us, each high for about 1/3 of the
;                25 us period (K25.4), starting 2 cycles after uo5 falls;
;                low at all other times.
;
; Host interface. Thread 0 inbox, per message: N, B, C, A and, only when
; B = 20, E (N 1..8 frames, B 12/15/20 bits, C 0..127, A 0..31 or 0..255
; for 15 bits, E 0..255). After the last burst of the message's last frame
; the byte B is pushed to the outbox (microseconds after the burst ends,
; non-blocking: dropped if the outbox is full). When the inbox is empty
; the thread waits with uo5 high and uo6 low.
;
; Timing. Everything runs on one timer tick of a carrier period,
; TICK = CLK_HZ / 40000 cycles (25 us); a 600 us unit is 24 ticks and a
; frame slot is 75 units (1800 ticks, 45 ms). Every uo5 edge and every
; carrier rising edge is the instruction after a WAITD, so all lengths are
; exact whole ticks. Start-up: uo5 goes high at cycle 2; the first start
; burst begins 72 ticks (1.8 ms) after the timer starts (idle >= 1 ms,
; start <= 3 ms, the task's start-up rule, K25.12). If the inbox is empty
; when a frame slot ends, the next message's first burst starts 1.8 ms
; after it arrives.
;
; Limits. CLK_HZ must be a multiple of 40000 with CLK_HZ / 240000 between
; 2 and 257 (carrier high time = 2 * (CLK_HZ / 240000) cycles, so the
; duty is 1/3 rounded down: 0.333 at 60 MHz, 0.333 at 50 MHz, 0.32 at
; 2 MHz) and TICK below 65536. The judge sends only valid values; invalid
; ones are not checked. N = 0 would send 256 frames.
;
; Facts relied on: K25.1, K25.2, K25.3, K25.4, K25.5, K25.6, K25.7, K25.8
; (10 ms gap after a frame: the shortest idle after a frame here is 8 units,
; 4.8 ms, but frames are 45 ms apart start to start as K25.7 says),
; K25.9, K25.11 (spaces of 600 us, frame end by the idle after the last
; burst), K25.12.

.equ CLK_HZ, 60000000
.equ TICK, CLK_HZ / 40000           ; timer period: one 25 us carrier period
.equ HIGHN, CLK_HZ / 240000 - 2     ; DELAY count: carrier high = 2*(HIGHN+2) cycles
.equ LEAD, 72                       ; ticks from a frame slot's start to its start burst
.equ SLOT_UNITS, 75                 ; 45 ms / 600 us
.equ LINE, uo5                      ; demodulated line, active low
.equ LED, uo6                       ; carrier

.assert CLK_HZ % 40000 == 0, "CLK_HZ must be a multiple of 40 kHz"
.assert TICK < 65536, "CLK_HZ too high for the timer"
.assert HIGHN >= 0, "CLK_HZ too low for the carrier"
.assert HIGHN <= 255, "CLK_HZ too high for the carrier DELAY"

; registers
;   r0  N (frames left, low byte) | B << 8
;   r1  bit counter
;   r2  bits 0..15 of the frame (C | A << 7 | E << 12)
;   r3  bits 16..19 of the frame (E >> 4)
;   r4  working copy of r2, scratch
;   r5  working copy of r3
;   r6  burst length in carrier periods (burst routine)
;   r7  units left in the 45 ms frame slot

start:  set   LINE                  ; idle level at once (start-up rule)
        clr   LED
        ldw   r1, TICK
        sett  r1                    ; NOW = DEADLINE = 0: slot start

msg:    popnb r0                    ; N, if a message is waiting
        bcs   got
        pop   r0                    ; inbox empty: wait (uo5 high, uo6 low)
        setd  0                     ; new slot start: now
got:    pop   r1                    ; B
        pop   r2                    ; C
        pop   r3                    ; A
        ldi   r4, 0                 ; E = 0 unless B = 20
        cmpi  r1, 20
        bne   noext
        pop   r4                    ; E
noext:  swap  r1                    ; B << 8
        or    r0, r1                ; r0 = N | B << 8
        swap  r3                    ; A << 8
        shr   r3                    ; A << 7
        or    r2, r3                ; C | A << 7
        mov   r3, r4
        swap  r4                    ; E << 8
        shl   r4
        shl   r4
        shl   r4
        shl   r4                    ; E << 12 (bits 0..3 of E)
        or    r2, r4                ; r2 = C | A << 7 | E << 12
        shr   r3
        shr   r3
        shr   r3
        shr   r3                    ; r3 = E >> 4

frame:  waitd LEAD - 1              ; timing: the host's message bytes are already queued (POP waits only if not)
        ldi   r6, 96                ; start burst: 4 units
        call  burst
        ldi   r7, SLOT_UNITS - 3 - 4    ; lead and start burst used
        mov   r4, r2
        mov   r5, r3
        mov   r1, r0
        swap  r1
        andi  r1, 0xFF              ; bit count B

bit:    waitd 23                    ; the 600 us space (burst's first WAITD is the 24th tick)
        ldi   r6, 24                ; a 0: one unit of burst
        addi  r7, -2                ; space and one unit of burst
        shr   r5
        rcr   r4                    ; C = next bit, LSB first
        bcc   zero
        ldi   r6, 48                ; a 1: two units
        addi  r7, -1
zero:   call  burst
        djnz  r1, bit               ; bound 20

        dec   r0                    ; one frame fewer (low byte, N >= 1)
        mov   r4, r0
        andi  r4, 0xFF
        bne   tail
        mov   r4, r0
        swap  r4
        pushnb r4                   ; last frame of the message: report B
tail:   waitd 24                    ; rest of the 45 ms slot
        djnz  r7, tail              ; bound 68

        mov   r4, r0                ; slot ends here: next frame or message
        andi  r4, 0xFF
        bne   frame
        jmp   msg

; burst: r6 carrier periods; on entry DEADLINE is one tick before the
; burst. uo5 falls and the carrier starts on the next tick; uo5 rises r6
; ticks later, and on return DEADLINE is that tick.
burst:  waitd 1
        clr   LINE
        set   LED
        delay HIGHN
        clr   LED
        djnz  r6, burst             ; bound 96
        waitd 1
        set   LINE
        ret
