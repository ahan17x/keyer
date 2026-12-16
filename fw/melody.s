; Melody demo: MIDI out, a WS2812 stick and a buzzer, both threads.
; Host: load, PC1 = t1_init, run both threads in one CTRL write; then stream
; events into inbox 0 and segments into inbox 1 (tools/melody.py does all of
; this, computes every number below from a note list, and reports what the
; pins should show).
;
; Clock CLK_HZ, 60 MHz (the hardened clock, DECISIONS D-066) unless set
; at load time (keyerasm -D CLK_HZ=..., D-063); the timing constants are
; derived from it, in core cycles, and tools/melody.py --clock must match. Pins: MIDI uo3 (pin 19), buzzer
; uo4 (pin 20), WS2812 data uo2 (pin 18).
;
; ---------------------------------------------------------------- thread 0
; MIDI and the LED stick, on one timer grid of MIDI_DIV cycles: one bit at
; 31,250 baud (MIDI 1.0, docs/FACTS.md M10; 1600 at 50 MHz, 1920 at 60), started once and
; restarted only after an LED frame. Every MIDI bit edge is two slots after
; a grid tick, so a message starts on a tick and its bits are exactly
; MIDI_DIV long.
;
; Events on inbox 0 (wait = ticks counted from the deadline the previous
; event left: the onset tick of a MIDI event plus 30, or tick 0 of the grid
; an LED frame restarted; at least 1):
;   1 w_lo w_hi b0 b1 b2 k g r b   MIDI message b0 b1 b2 at the tick, then
;                                  an LED frame (below), then a new grid
;   2 w_lo w_hi b0 b1 b2           MIDI message only
;   3 w_lo w_hi mode k g r b       the switch: LED mode := mode at the tick,
;                                  then an LED frame, then a new grid
;   0x80..0xFF                     end (this byte alone): push 0x00 on
;                                  outbox 0, halt
; Outbox 0: 0xE0 if a MIDI event was popped after its own onset tick had passed
; (the host fell behind; the event still runs, late); 0x00 at the end.
;
; LED frame: 8 LEDs, GRB, MSB first (WS2812B datasheet, FACTS O1, O2). LED i
; is lit with (g, r, b) if mode 0 and i = k, or mode 1 and i <= k; dark
; otherwise. The frame starts WS_ALIGN slots after the grid tick that
; follows the call, so its timing is fixed; its bits are timed by the timer
; at one tick per slot. After the frame the grid restarts (SETT) at a fixed
; number of cycles after that tick, which tools/melody.py knows.
;
; WS2812 timing, in cycles (datasheet windows: T0H 0.25-0.55 us, T1H
; 0.65-0.95 us, T0L 0.70-1.00 us, T1L 0.30-0.60 us):
;   at 50 MHz WS_T0H 20 (0.40 us), WS_T1H 36 (0.72 us), WS_BIT 62 (1.24
;   us), so T0L 42 (0.84 us) and T1L 26 (0.52 us); at 60 MHz 24 (0.40 us),
;   44 (0.73 us), 76 (1.27 us), T0L 52 (0.87 us), T1L 32 (0.53 us). The 13
;   slots (16 at 60 MHz) from the fall of a 1 to the next rise hold the
;   byte bookkeeping (at most 10 slots, at the end of an LED; keyerasm
;   --check-timing checks it).
;
; ---------------------------------------------------------------- thread 1
; The buzzer: segments on inbox 1, each played on a timer restarted by SETT
; at its start, so every edge time follows from the segment list:
;   flags p_lo p_hi k n_lo n_hi
;     flags bit 0: 1 = tone (the pin toggles), 0 = rest (the pin stays low);
;     flags >= 0x80: end, this byte alone (push 0x00 on outbox 1, halt).
;     The timer period is p cycles (1..65535); every k ticks (1..255) is one
;     half-period of k * p cycles; the segment lasts n half-periods
;     (1..65535). A tone has n even, so the pin ends low.
; Outbox 1: 0xE1 if a segment was not in the inbox when it was due (the
; host fell behind: every later edge is then late by the wait); 0x00 at the
; end.
;
; Registers, thread 0: r0 shift register, r1 bit counter (MIDI_DIV at
; init), r2 wait, r3 b0 then the byte counter, r4-r6 the MIDI bytes; in the frame
; r3 G:R, r4 B:0, r6 lit mask, r7 type and in the frame the LED mask; r5
; the LED mode. Thread 1: r0 toggle mask, r1 period, r2 k, r3 n, r4
; scratch, r5 pin state, r6 k counter.

.equ CLK_HZ, 60000000   ; default the hardened clock (D-066); keyerasm -D sets another (D-063)
.equ MIDI_BAUD, 31250                   ; MIDI 1.0, docs/FACTS.md M10
.equ MIDI_DIV, (CLK_HZ + MIDI_BAUD / 2) / MIDI_BAUD
; WS2812 times in ns, to cycles rounded to the nearest even number (the bit
; timer ticks once per slot, 2 cycles)
.equ WS_T0H_NS, 400
.equ WS_T1H_NS, 720
.equ WS_BIT_NS, 1250
.equ WS_T0H, 2 * ((CLK_HZ / 1000 * WS_T0H_NS + 1000000) / 2000000)
.equ WS_T1H, 2 * ((CLK_HZ / 1000 * WS_T1H_NS + 1000000) / 2000000)
.equ WS_BIT, 2 * ((CLK_HZ / 1000 * WS_BIT_NS + 1000000) / 2000000)
.assert MIDI_DIV <= 65535, "MIDI_DIV above 65535 (clock above 2 GHz)"
.assert WS_BIT / 2 - WS_T1H / 2 >= 13, "WS2812: fewer than 13 slots from the fall of a 1 to the next rise, the longest path keyerasm --check-timing finds there (clock below 48 MHz)"
.equ MIDI, uo3
.equ BUZ, uo4
.equ WS, uo2

.equ WS_K0, WS_T0H / 2                  ; slots: rise to the fall of a 0
.equ WS_K1, WS_T1H / 2 - WS_K0          ; fall of a 0 to the fall of a 1
.equ WS_K2, WS_BIT / 2 - WS_T1H / 2     ; fall of a 1 to the next rise

; ---------------------------------------------------------------- thread 0
t0_init:
        set   MIDI              ; MIDI idles high
        clr   WS
        ldi   r5, 0             ; LED mode 0
        ldw   r1, MIDI_DIV
        sett  r1                ; the grid
t0_event:
        pop   r7                ; type
        cmpi  r7, 0x80
        bcc   t0_end            ; type >= 0x80: the end, one byte
        pop   r2                ; wait, low byte
        pop   r4                ; wait, high byte
        swap  r4
        or    r2, r4
        cmpi  r7, 3
        beq   t0_switch
        pop   r3                ; b0
        pop   r4                ; b1
        pop   r6                ; b2
        rdt   r1                ; ticks since the deadline the last event left
        cmp   r1, r2            ; C = 1: fewer than the wait, the onset is ahead
        bcs   t0_prep
        ldi   r1, 0xE0          ; late: tell the host (the event still runs)
        pushnb r1
t0_prep:
        mov   r0, r3
        ldih  r0, 0xFF          ; ones above the data: stop bit and idle
        shl   r0                ; bit 0 = start bit (0), bits 8:1 = data
        ldi   r1, 9             ; start + 8 data bits per loop
        ldi   r3, 3             ; three bytes (b0 is in r0 now)
        rcr   r0                ; C = the start bit
t0_wait:
        waitd 1                 ; timing: waits on the host's next event (the pops above); late is reported by the RDT check (0xE0)
        djnz  r2, t0_wait
midi_bit:
        wrc   MIDI              ; two slots after the tick
        rcr   r0
        waitd 1
        djnz  r1, midi_bit
        wrc   MIDI              ; the stop bit, also two slots after the tick
        mov   r0, r4            ; the next byte
        mov   r4, r6
        ldih  r0, 0xFF
        shl   r0
        ldi   r1, 9
        rcr   r0
        waitd 1                 ; end of the stop bit
        djnz  r3, midi_bit
        cmpi  r7, 1
        bne   t0_event          ; type 2: done, the deadline is the onset + 30
        call  led_frame
        bra   t0_event

t0_switch:
        pop   r5                ; the new mode, read now, used at the tick
t0_sw_wait:
        waitd 1                 ; timing: waits on the host's next event (the pops above)
        djnz  r2, t0_sw_wait
        call  led_frame
        bra   t0_event

t0_end:
        ldi   r0, 0
        push  r0
        halt

; LED frame: pops k g r b, draws, restarts the grid. Uses r0-r4, r6, r7.
led_frame:
        pop   r6                ; k
        pop   r3                ; g
        pop   r0                ; r
        pop   r4                ; b
        swap  r3
        or    r3, r0            ; r3 = G:R, sent as one 16-bit chunk
        swap  r4                ; r4 = B:0, an 8-bit chunk
        ldi   r7, 1
        cmpi  r6, 0
        beq   lf_mode
lf_shift:
        shl   r7
        djnz  r6, lf_shift      ; r7 = 1 << k; bound 7
lf_mode:
        cmpi  r5, 0
        beq   lf_go
        shl   r7
        dec   r7                ; mode 1: LEDs 0..k
lf_go:
        ldih  r7, 1             ; the end marker above LED 7
        ldi   r1, 0             ; chunk phase: 0 = the next chunk starts an LED
        ldi   r0, 2
        waitd 1                 ; the next grid tick: the frame's time origin. timing: the pops above take bytes of the event already popped from, which the host pushes whole (tools/melody.py, events)
        sett  r0                ; bit timer, one tick per slot
        bra   ws_led
ws_bit:
        waitd WS_K2             ; end of the low phase. timing: at most 10 slots of bookkeeping, 13 allowed
        set   WS                ; rise
        shl   r0                ; C = this bit
        waitd WS_K0
        wrc   WS                ; a 0 falls here
        waitd WS_K1
        clr   WS                ; a 1 falls here
        djnz  r2, ws_bit
        xori  r1, 1             ; chunk done: G:R -> B, or B -> the next LED
        beq   ws_led
        mov   r0, r4            ; B
        and   r0, r6
        ldi   r2, 8
        bra   ws_bit
ws_led:
        shr   r7                ; C = this LED is lit; Z = past LED 7
        beq   ws_done
        ldi   r6, 0
        sbc   r6, r6            ; r6 = 0xFFFF if lit, else 0
        mov   r0, r3            ; G:R
        and   r0, r6
        ldi   r2, 16
        bra   ws_bit
ws_done:
        ldw   r1, MIDI_DIV
        sett  r1                ; the new grid: tick 0 is now
        ret

; ---------------------------------------------------------------- thread 1
t1_init:
        clr   BUZ
        ldi   r5, 0
t1_seg:
        bfe   t1_under          ; timing: not taken when the host keeps up
t1_pop:
        pop   r0                ; flags
        cmpi  r0, 0x80
        bcc   t1_end            ; flags >= 0x80: the end, one byte
        pop   r1                ; period, low
        pop   r4                ; period, high
        swap  r4
        or    r1, r4
        pop   r2                ; k
        pop   r3                ; n, low
        pop   r4                ; n, high
        swap  r4
        or    r3, r4
        andi  r0, 1             ; toggle mask: 1 tone, 0 rest
        sett  r1
t1_half:
        mov   r6, r2
t1_tick:
        waitd 1
        djnz  r6, t1_tick
        xor   r5, r0
        outr  BUZ, r5           ; the edge: three slots after the k-th tick
        djnz  r3, t1_half
        bra   t1_seg
t1_under:
        ldi   r4, 0xE1
        pushnb r4
        bra   t1_pop            ; wait for the segment, late
t1_end:
        clr   BUZ
        ldi   r0, 0
        push  r0
        halt
