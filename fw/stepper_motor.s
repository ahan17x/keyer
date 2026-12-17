; stepper_motor.s: STEP/DIR motion controller for a stepper motor driver
; (A4988, DRV8825), decoded by sigrok `stepper_motor`.
;
; What it does. Thread 0 takes moves from its inbox and makes, for each
; move, n STEP pulses with DIR set to the move's direction. Every rising
; STEP edge after the very first comes exactly P us after the previous one,
; where P is the period of the move the new step belongs to (so the first
; step of a move is timed from the last step of the move before it). The
; time base is the thread timer at 1 tick = 1 us (CLK_HZ / 10^6 cycles);
; every edge is written one slot after a WAITD, so all edges sit at the
; same offset from their tick and the period is exact in cycles.
;   rise (tick T), STEP high 2 us, fall (T + 2), next move read and DIR
;   written right after the fall, rise again at T + P.
; The very first rise comes 2 us after the SETT that follows reading the
; first move (2.3 to 2.4 us after cycle 0), DIR having been set 2 us before.
;
; Pins: STEP = uo5 (pin 21), DIR = uo6 (pin 22). Both 0 from reset; STEP
; never rises except for a step (no initialising pulse).
;
; Host interface: thread 0's inbox, moves of 3 bytes C, PL, PH.
;   C bit 7 = direction (1: DIR high, the decoder's +1), C bits 6:0 = n
;   steps (1..127); P = PL + 256 * PH = step period in us, 4..65535.
;   Outbox not used. Thread 1 not used.
;
; Limits.
;   - P below 4 is not supported (P - 4 would wrap: a very long wait).
;   - n = 0: the move is dropped without changing DIR; the next move is then
;     read with blocking POPs and its first step comes 2 us after it is
;     read (the time base is restarted), not on the old grid.
;   - Inbox ran dry at a move boundary: the move is read when it arrives,
;     the timer restarted, DIR set, and the first step comes 2 us later
;     (STEP has been low since long before; DIR setup 2 us). After the
;     last move the thread waits in POP with STEP low.
;   - CLK_HZ must be a whole number of MHz, 50 MHz or more (the path from
;     the falling edge through reading a move must fit in one 1 us tick:
;     18 slots, 25 available at 50 MHz). Checked by .assert.
;
; Facts relied on (TASK.md): K39.1 (one step per rising edge), K39.2
; (250 kHz, P >= 4 us), K39.3/K39.4 (STEP high and low >= 1.9 us: high is
; 2 us, low P - 2 >= 2 us), K39.5/K39.6 (DIR setup/hold: DIR changes 26 cycles
; after the fall and >= 1.48 us before the next rise), K39.7 (DIR
; level sets the direction at the rising edge), K39.8 (STEP/DIR low at
; reset = no step), K39.10/K39.11 (decoder: +1 when DIR high at the rise).

.equ CLK_HZ, 60000000
.equ TICK, CLK_HZ / 1000000          ; cycles per 1 us timer tick
.assert CLK_HZ % 1000000 == 0, "CLK_HZ must be a whole number of MHz"
.assert CLK_HZ >= 50000000, "below 50 MHz the move read does not fit one tick"
.assert TICK <= 255, "TICK must fit LDI"

.equ STEP, uo5
.equ DIR, uo6

; registers
;   r0 scratch (direction bit), r1 C, r2 PL, r3 PH
;   r4 steps left in the move, r5 wait counter, r6 P (us), r7 TICK

        ldi   r7, TICK                ; first move: read it like a dry inbox
; ---------------------------------------------------------------- slow read
; A move read with blocking POPs (the first move, a dry inbox, or after an
; n = 0 move). The timer is restarted after the move is complete, so the
; first step comes 2 ticks after it: STEP has been low at least that long
; and DIR is set 2 us before the rise.
dry:    pop   r1
dry2:   pop   r2
dry3:   pop   r3
        mov   r4, r1
        andi  r4, 0x7F
        beq   dry                     ; n = 0: drop the move
        sett  r7                      ; 1 us ticks from here
        mov   r0, r1
        addi  r0, -128                ; C = carry of C + 0xFF80 = C bit 7 = direction
        wrc   DIR
        mov   r6, r3
        swap  r6
        or    r6, r2
        waitd 1


; ---------------------------------------------------------------- step loop
; `last` is the WAITD that times every rising edge but the first.
last:   waitd 1
rise:   set   STEP                    ; rising edge at tick T
        waitd 2
        clr   STEP                    ; falling edge at T + 2 (high 2 us)
        djnz  r4, same                ; more steps in this move
        ; move done: read the next one (it is normally waiting in the inbox)
        popnb r1
        bcc   dry
        popnb r2
        bcc   dry2
        popnb r3
        bcc   dry3
        mov   r4, r1
        andi  r4, 0x7F                ; n
        beq   dry                     ; n = 0: drop the move
        mov   r0, r1
        addi  r0, -128                ; C = carry of C + 0xFF80 = C bit 7 = direction
        wrc   DIR                     ; DIR changes 26 cycles after the fall
        mov   r6, r3
        swap  r6
        or    r6, r2                  ; P
same:   waitd 1                       ; T + 3
        mov   r5, r6
        addi  r5, -4                  ; T + 3 + (P - 4) + 1 = T + P
wl:     cmpi  r5, 128
        bcs   wbits
        waitd 128
        addi  r5, -128
        bra   wl                      ; bound 511
wbits:  shr   r5
        bcc   wb1
        waitd 1
wb1:    shr   r5
        bcc   wb2
        waitd 2
wb2:    shr   r5
        bcc   wb3
        waitd 4
wb3:    shr   r5
        bcc   wb4
        waitd 8
wb4:    shr   r5
        bcc   wb5
        waitd 16
wb5:    shr   r5
        bcc   wb6
        waitd 32
wb6:    shr   r5
        bcc   last
        waitd 64
        bra   last

