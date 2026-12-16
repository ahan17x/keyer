; Song demo: a whole song as MIDI on one thread, the buzzer and the WS2812
; stick on the other, both streamed from the host (DECISIONS D-058).
; Host: load, PC1 = t1_init, fill both inboxes, run both threads in one CTRL
; write, then keep both inboxes topped up with whole events (tools/song.py
; does all of this and computes, from the plan, the cycle of every MIDI
; start bit, buzzer edge and LED frame).
;
; Clock CLK_HZ, 60 MHz (the hardened clock, DECISIONS D-066) unless set
; at load time (keyerasm -D CLK_HZ=..., D-063); the timing constants are
; derived from it, in core cycles, and tools/song.py --clock must match. Pins: MIDI uo3 (pin 19), buzzer
; uo4 (pin 20), WS2812 data uo2 (pin 18).
;
; ---------------------------------------------------------------- thread 0
; MIDI only, on one timer grid of MIDI_DIV cycles (one bit at 31,250 baud,
; FACTS M10), started once and never restarted: the start bit of grid tick
; T is at a fixed cycle A + MIDI_DIV T. Events on inbox 0:
;   h [w_lo] b1 .. bn   h = n:2 long:1 w:5. n (1..3) bytes are sent back
;                       to back, the first start bit at the tick `wait` after
;                       the deadline the previous event left: wait = w if
;                       long = 0, else 256 w + w_lo (the byte w_lo follows h
;                       only then). wait is at least 1. The bytes are sent as
;                       given: the host leaves out a repeated status byte
;                       (running status). The deadline after the event is its
;                       tick + 10 n. Most messages in a burst are 3 bytes
;                       here: h and two data bytes.
;   h [w_lo]            n = 0, wait > 0: no message, the deadline moves on
;                       by wait (for gaps longer than 8191 ticks).
;   0                   the end: push 0x00 on outbox 0, halt.
; Outbox 0: 0xE0 if an event was popped after its tick had passed (the host
; fell behind). The message then goes out whole one tick later and every
; later message is late by as much. The run continues.
;
; ---------------------------------------------------------------- thread 1
; The buzzer, and the LED frames that follow it. Segments are played on a
; timer that SETT restarts at each segment's start, so every edge time
; follows from the event list:
;   flags p_lo p_hi k n_lo n_hi
;     flags 0: rest (the pin stays low), 1: tone (the pin toggles). The
;     timer period is p cycles (1..65535). Every k ticks (1..255) is one
;     half-period of k * p cycles. The segment lasts n half-periods
;     (1..65535). A tone has n even, so the pin ends low.
;   2 mask gr b         an LED frame: LED i lit with (g, r, b) if bit i of
;                       mask is set, else dark, where gr = g << 4 | r (g and
;                       r at most 15: four bytes, so a whole note, rest +
;                       frame + tone, is 16 bytes and fits in the inbox).
;                       GRB, MSB first (WS2812B datasheet, FACTS O1, O2).
;                       It takes a fixed time (tools/song.py, FRAME_STEP).
;   flags >= 0x80       the end, this byte alone: push 0x00 on outbox 1, halt.
; Outbox 1: 0xE1 if an event was not in the inbox when it was due (the host
; fell behind: every later edge is late by the wait). 0x00 at the end.
;
; WS2812 timing, in cycles (datasheet windows: T0H 0.25-0.55 us, T1H
; 0.65-0.95 us, T0L 0.70-1.00 us, T1L 0.30-0.60 us): at 50 MHz WS_T0H 20
; (0.40 us), WS_T1H 36 (0.72 us), WS_BIT 62 (1.24 us), so T0L 42 (0.84 us)
; and T1L 26 (0.52 us); at 60 MHz 24, 44, 76 (0.40, 0.73, 1.27 us). These
; are fw/melody.s's constants and bit loop.
;
; Registers, thread 0: r0 shift register, r1 bit counter, r2 wait, r3 byte
; counter, r4 and r6 the bytes after the first (r4 first w_lo), r5
; scratch, r7 h, then n << 6.
; Thread 1: r0 toggle mask, r1 period, r2 k, r3 n, r4 scratch, r5 pin
; state, r6 k counter; in a frame r0-r4, r6, r7.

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
        ldw   r1, MIDI_DIV
        sett  r1                ; the grid
t0_event:
        pop   r7                ; h = n:2 long:1 w:5
        mov   r2, r7
        andi  r2, 0x1F          ; w
        mov   r4, r7
        andi  r4, 0x20
        beq   t0_short
        pop   r4                ; w_lo
        swap  r2
        or    r2, r4            ; wait = 256 w + w_lo
t0_short:
        andi  r7, 0xC0          ; r7 = n << 6
        beq   t0_noop
        pop   r0                ; the first byte
        ldi   r3, 1
        cmpi  r7, 0x40
        beq   t0_check
        pop   r4
        ldi   r3, 2
        cmpi  r7, 0x80
        beq   t0_check
        pop   r6
        ldi   r3, 3
t0_check:
        rdt   r5                ; ticks since the deadline the last event left
        cmp   r5, r2            ; C = 1: fewer than the wait, the tick is ahead
        bcs   t0_prep
        ldi   r5, 0xE0          ; late: tell the host, send it whole next tick
        pushnb r5
        ldih  r0, 0xFF
        shl   r0
        ldi   r1, 9
        rcr   r0                ; C = the start bit
        setd  0
        waitd 1                 ; timing: only when late (0xE0 pushed)
        bra   midi_bit
t0_prep:
        ldih  r0, 0xFF          ; ones above the data: stop bit and idle
        shl   r0                ; bit 0 = start bit (0), bits 8:1 = data
        ldi   r1, 9             ; start + 8 data bits per loop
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
        bra   t0_event

t0_noop:
        cmpi  r2, 0
        beq   t0_end            ; h = 0: the end
t0_nwait:
        waitd 1                 ; timing: waits on the host's next event (the pops above)
        djnz  r2, t0_nwait
        bra   t0_event

t0_end:
        ldi   r0, 0
        push  r0
        halt

; ---------------------------------------------------------------- thread 1
t1_init:
        clr   BUZ
        clr   WS
        ldi   r5, 0
t1_seg:
        bfe   t1_under          ; timing: not taken when the host keeps up
t1_pop:
        pop   r0                ; flags
        cmpi  r0, 0x80
        bcc   t1_end            ; flags >= 0x80: the end, one byte
        cmpi  r0, 2
        beq   t1_frame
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
        bra   t1_pop            ; wait for the event, late
t1_end:
        clr   BUZ
        ldi   r0, 0
        push  r0
        halt

; LED frame: pops mask gr b and draws it, in a time that does not depend
; on the data. Uses r0-r4, r6, r7.
t1_frame:
        pop   r7                ; the lit mask
        pop   r3                ; g << 4 | r
        pop   r4                ; b
        mov   r0, r3
        andi  r0, 0x0F          ; r
        shr   r3
        shr   r3
        shr   r3
        shr   r3                ; g
        swap  r3
        or    r3, r0            ; r3 = G:R, sent as one 16-bit chunk
        swap  r4                ; r4 = B:0, an 8-bit chunk
        ldih  r7, 1             ; the end marker above LED 7
        ldi   r1, 0             ; chunk phase: 0 = the next chunk starts an LED
        ldi   r0, 2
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
        waitd WS_K2             ; the last bit's low phase, so the frame's length is fixed
        ldi   r5, 0             ; the buzzer pin is low
        bra   t1_seg
