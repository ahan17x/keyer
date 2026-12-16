; seven_segment.s: one common-cathode seven-segment digit, MAX7219 code-B style.
;
; What it does. Thread 0 takes one code byte per character from its inbox
; and shows it for one 160 us slot (K21.5): the code-B pattern of the low
; nibble (K21.1, K21.2; 0xF is blank) lit for 155 us, then all seven lines
; low for 5 us (K21.6). The display is blank from power-up (K21.7): within
; a few cycles of the start all seven lines are driven low, and the first
; character comes at least one 5 us tick after that.
; Common cathode: a segment is lit while its line is high (K21.3, K21.4).
;
; Pins (bench set): A uo5 (21), B uo6 (22), C uo7 (23), D uio4, E uio5,
; F uio6, G uio7 (uio4-7 push-pull outputs; uio0-3 stay inputs). No DP.
;
; In-between states (K21.8, K21.9). A, B and C are written one instruction
; at a time and D-G together (OUTB), so a change of character passes through
; in-between states, each held 2 cycles. Every code has its own order of
; writes, found by a search over the 128 states, in which no in-between
; state is in the decoder's K21.9 table; where no plain order exists
; (1, 8, H) the path goes through a state with an extra segment lit for one
; instruction (D and F, 0A, is not in the table). Each change is at most
; five writes (4 slots, 8 cycles: 0.13 us at 60 MHz, 0.67 us at 12 MHz).
;
; Host interface. Thread 0's inbox: one code-B byte per character, bits 7:4
; ignored. Outbox not used. Thread 1 not used (never started).
; A byte already queued when a slot's blank begins is shown at the next
; slot start, 5 us later. Inbox still empty at the end of the blank: the
; display stays blank and the thread waits (POP); the byte is lit as soon
; as it is dispatched, 31 to 32 cycles after it arrives (0.5 us at 60 MHz,
; 2.7 us at 12 MHz); the blank before it has already lasted its 5 us.
;
; Timing. tick = CLK_HZ / 200000 cycles (5 us), thread 0's timer period.
; Each slot restarts the timer (SETT) just before its first on write, so
; a slot's times never depend on how it started (no WAITD catching up after an
; idle, no NOW wrap): WAITD 31 ends the lit part, the off writes, then
; SETD 1 and POPT wait for the next byte until the next slot start.
; Measured on the simulator: lit = 155 us -6..+2 cycles, blank = 5 us
; -6..+2 cycles (0.5 us at 12 MHz); a change is 1 to 5 writes, 0..8 cycles.
;
; Limits. CLK_HZ must be a multiple of 200000 and at least 8000000 (a tick
; of at least 40 cycles: the off writes and the dispatch, 17 slots at most,
; fit in the 5 us blank; 12, 50 and 60 MHz are fine). A byte that arrives
; in the last ~12 slots of a blank is lit when dispatched, so that blank
; is up to ~12 slots longer (0.4 us at 60 MHz, 2 us at 12 MHz); the lit
; time stays exact.
; 208 words at any CLK_HZ.
;
; Facts relied on: K21.1, K21.2, K21.3, K21.4, K21.5, K21.6, K21.7, K21.8,
; K21.9.

        .equ  CLK_HZ, 60000000
        .equ  TICK, CLK_HZ / 200000         ; 5 us in cycles
        .assert CLK_HZ % 200000 == 0, "CLK_HZ must be a multiple of 200 kHz"
        .assert TICK >= 40, "CLK_HZ too low for the 5 us blank"
        .assert TICK <= 65535, "CLK_HZ too high for the timer"

        .equ  SEG_A, 21                     ; uo5
        .equ  SEG_B, 22                     ; uo6
        .equ  SEG_C, 23                     ; uo7
                                            ; D-G: uio4-uio7 via OUTB

start:  ldi   r7, 0                         ; r7 = 0 for the whole program
        outb  r7                            ; uio_out = 0 (pads still released)
        ldi   r0, 0xF0
        outoe r0                            ; uio4-7 driven low: all seven lines low (K21.7)
        ldw   r6, TICK
        sett  r6                            ; NOW = DEADLINE = 0
        ; fall into slotend: the first character comes at tick 1 or later

; End of a slot's lit part (or the start): DEADLINE is the tick at which the
; blank began (NOW = DEADLINE). The next slot starts one tick later.
slotend:
        setd  1                             ; DEADLINE = next slot start
        popt  r0                            ; a byte, or the slot start with none
        bcs   idle
disp:   andi  r0, 0x0F                      ; K21.2: low nibble only
        ldi   r1, jtab
        add   r1, r0
        jmpr  r1

; No byte by the end of the blank: stay blank and wait. The blank has
; lasted its 5 us already, so the character is lit as soon as the byte is
; dispatched; SETD 0 keeps the WAITD 0 from waiting for a NOW that wrapped.
idle:   pop   r0
        setd  0                             ; DEADLINE = NOW: the WAITD 0 of the slot
        bra   disp                          ; completes at once, however long the wait

jtab:   jmp   code_0
        jmp   code_1
        jmp   code_2
        jmp   code_3
        jmp   code_4
        jmp   code_5
        jmp   code_6
        jmp   code_7
        jmp   code_8
        jmp   code_9
        jmp   code_A
        jmp   code_B
        jmp   code_C
        jmp   code_D
        jmp   code_E
        jmp   code_F

; One routine per code: load the D-G values the path needs, wait for the
; slot start, the on writes, wait 31 ticks, the off writes. The comment on
; each write gives the A-G state (bit 6 = A ... bit 0 = G) it leaves.
code_0:                                ; '0' 7E
        ldi   r2, 0x70           ; D-G = E
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        set   SEG_A           ; -> 40 (not in K21.9)
        set   SEG_B           ; -> 60 (not in K21.9)
        outb  r2              ; -> 6E (not in K21.9)
        set   SEG_C           ; -> 7E
        waitd 31               ; 155 us lit
        clr   SEG_C           ; -> 6E (not in K21.9)
        outb  r7              ; -> 60 (not in K21.9)
        clr   SEG_B           ; -> 40 (not in K21.9)
        clr   SEG_A           ; -> 00
        jmp   slotend
code_1:                                ; '1' 30
        ldi   r2, 0x50           ; D-G = A
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        outb  r2              ; -> 0A (not in K21.9)
        set   SEG_C           ; -> 1A (not in K21.9)
        set   SEG_B           ; -> 3A (not in K21.9)
        outb  r7              ; -> 30
        waitd 31               ; 155 us lit
        outb  r2              ; -> 3A (not in K21.9)
        clr   SEG_B           ; -> 1A (not in K21.9)
        clr   SEG_C           ; -> 0A (not in K21.9)
        outb  r7              ; -> 00
        jmp   slotend
code_2:                                ; '2' 6D
        ldi   r2, 0xB0           ; D-G = D
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        set   SEG_A           ; -> 40 (not in K21.9)
        outb  r2              ; -> 4D (not in K21.9)
        set   SEG_B           ; -> 6D
        waitd 31               ; 155 us lit
        clr   SEG_B           ; -> 4D (not in K21.9)
        outb  r7              ; -> 40 (not in K21.9)
        clr   SEG_A           ; -> 00
        jmp   slotend
code_3:                                ; '3' 79
        ldi   r2, 0x90           ; D-G = 9
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        set   SEG_A           ; -> 40 (not in K21.9)
        outb  r2              ; -> 49 (not in K21.9)
        set   SEG_C           ; -> 59 (not in K21.9)
        set   SEG_B           ; -> 79
        waitd 31               ; 155 us lit
        clr   SEG_B           ; -> 59 (not in K21.9)
        clr   SEG_C           ; -> 49 (not in K21.9)
        outb  r7              ; -> 40 (not in K21.9)
        clr   SEG_A           ; -> 00
        jmp   slotend
code_4:                                ; '4' 33
        ldi   r2, 0xC0           ; D-G = 3
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        outb  r2              ; -> 03 (not in K21.9)
        set   SEG_C           ; -> 13 (not in K21.9)
        set   SEG_B           ; -> 33
        waitd 31               ; 155 us lit
        clr   SEG_B           ; -> 13 (not in K21.9)
        clr   SEG_C           ; -> 03 (not in K21.9)
        outb  r7              ; -> 00
        jmp   slotend
code_5:                                ; '5' 5B
        ldi   r2, 0xD0           ; D-G = B
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        outb  r2              ; -> 0B (not in K21.9)
        set   SEG_C           ; -> 1B (not in K21.9)
        set   SEG_A           ; -> 5B
        waitd 31               ; 155 us lit
        clr   SEG_A           ; -> 1B (not in K21.9)
        clr   SEG_C           ; -> 0B (not in K21.9)
        outb  r7              ; -> 00
        jmp   slotend
code_6:                                ; '6' 5F
        ldi   r2, 0xF0           ; D-G = F
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        set   SEG_A           ; -> 40 (not in K21.9)
        set   SEG_C           ; -> 50 (not in K21.9)
        outb  r2              ; -> 5F
        waitd 31               ; 155 us lit
        outb  r7              ; -> 50 (not in K21.9)
        clr   SEG_C           ; -> 40 (not in K21.9)
        clr   SEG_A           ; -> 00
        jmp   slotend
code_7:                                ; '7' 70
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        set   SEG_A           ; -> 40 (not in K21.9)
        set   SEG_C           ; -> 50 (not in K21.9)
        set   SEG_B           ; -> 70
        waitd 31               ; 155 us lit
        clr   SEG_B           ; -> 50 (not in K21.9)
        clr   SEG_C           ; -> 40 (not in K21.9)
        clr   SEG_A           ; -> 00
        jmp   slotend
code_8:                                ; '8' 7F
        ldi   r2, 0x50           ; D-G = A
        ldi   r3, 0xF0           ; D-G = F
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        outb  r2              ; -> 0A (not in K21.9)
        set   SEG_C           ; -> 1A (not in K21.9)
        set   SEG_B           ; -> 3A (not in K21.9)
        outb  r3              ; -> 3F (not in K21.9)
        set   SEG_A           ; -> 7F
        ldi   r4, 0x30           ; D-G = C
        waitd 31               ; 155 us lit
        clr   SEG_A           ; -> 3F (not in K21.9)
        clr   SEG_C           ; -> 2F (not in K21.9)
        outb  r4              ; -> 2C (not in K21.9)
        clr   SEG_B           ; -> 0C (not in K21.9)
        outb  r7              ; -> 00
        jmp   slotend
code_9:                                ; '9' 7B
        ldi   r2, 0xD0           ; D-G = B
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        outb  r2              ; -> 0B (not in K21.9)
        set   SEG_A           ; -> 4B (not in K21.9)
        set   SEG_B           ; -> 6B (not in K21.9)
        set   SEG_C           ; -> 7B
        waitd 31               ; 155 us lit
        clr   SEG_C           ; -> 6B (not in K21.9)
        clr   SEG_B           ; -> 4B (not in K21.9)
        clr   SEG_A           ; -> 0B (not in K21.9)
        outb  r7              ; -> 00
        jmp   slotend
code_A:                                ; '-' 01
        ldi   r2, 0x80           ; D-G = 1
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        outb  r2              ; -> 01
        waitd 31               ; 155 us lit
        outb  r7              ; -> 00
        jmp   slotend
code_B:                                ; 'E' 4F
        ldi   r2, 0xF0           ; D-G = F
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        set   SEG_A           ; -> 40 (not in K21.9)
        outb  r2              ; -> 4F
        waitd 31               ; 155 us lit
        outb  r7              ; -> 40 (not in K21.9)
        clr   SEG_A           ; -> 00
        jmp   slotend
code_C:                                ; 'H' 37
        ldi   r2, 0xE0           ; D-G = 7
        ldi   r3, 0x50           ; D-G = A
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        outb  r3              ; -> 0A (not in K21.9)
        set   SEG_C           ; -> 1A (not in K21.9)
        set   SEG_B           ; -> 3A (not in K21.9)
        outb  r2              ; -> 37
        waitd 31               ; 155 us lit
        outb  r3              ; -> 3A (not in K21.9)
        clr   SEG_B           ; -> 1A (not in K21.9)
        clr   SEG_C           ; -> 0A (not in K21.9)
        outb  r7              ; -> 00
        jmp   slotend
code_D:                                ; 'L' 0E
        ldi   r2, 0x70           ; D-G = E
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        outb  r2              ; -> 0E
        waitd 31               ; 155 us lit
        outb  r7              ; -> 00
        jmp   slotend
code_E:                                ; 'P' 67
        ldi   r2, 0xE0           ; D-G = 7
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        set   SEG_A           ; -> 40 (not in K21.9)
        set   SEG_B           ; -> 60 (not in K21.9)
        outb  r2              ; -> 67
        waitd 31               ; 155 us lit
        outb  r7              ; -> 60 (not in K21.9)
        clr   SEG_B           ; -> 40 (not in K21.9)
        clr   SEG_A           ; -> 00
        jmp   slotend
code_F:                                ; ' ' 00
        waitd 0                ; timing: slot start; after a POPT or POP wait it is late on purpose (SETD 0: lit at once)
        sett  r6                     ; slot time counts from here
        waitd 31
        jmp   slotend
