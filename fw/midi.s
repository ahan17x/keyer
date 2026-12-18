; midi.s: Keyer as a MIDI OUT port (T2-8), thread 0 only.
;
; What it does. Thread 0 pops a stream of complete MIDI messages from its
; inbox and sends every byte on uo5 as a 31250 baud 8-N-1 UART frame, in
; inbox order, using running status: a channel status byte (80-EF) equal to
; the running status is dropped (no frame, no frame time). The running
; status is the last channel status byte sent; none at reset; set to none by
; any byte F0-F7; left unchanged by a real-time byte F8-FF, which is sent
; where it comes, also inside a message or a system exclusive.
;
; Pins. uo5 (pin 21) only: the UART output of a MIDI OUT circuit, idle high,
; start bit low, data D0..D7 LSB first, stop bit high (KT8.3, KT8.6). It is
; driven high by the first instruction (cycle 0, on the pad from cycle 1).
;
; Host interface. Inbox of thread 0: the MIDI byte stream (complete
; messages, each with its status byte). The outbox is not used. Thread 1 is
; not used.
;
; Timing. T = CLK_HZ / 31250 cycles (1920 at 60 MHz, 1600 at 50 MHz, 128 at
; 4 MHz), the thread-0 timer period, set once; the timer is never restarted,
; so every edge is a fixed offset (one slot) after a tick. The first start
; bit falls on tick 10 after SETT, about 10 T after uo5 rose. For each byte
; the loop does SETD 0 then WAITD 1: the start bit falls on the first tick
; after the byte is ready, which is the tick that ends the previous stop bit
; when the inbox holds bytes (frames back to back, start edges exactly 10 T
; apart) and later only when the inbox ran empty. Inside a frame each bit
; edge is one WAITD 1 after the last (exactly k T after the start edge).
;
; Limits. CLK_HZ / 31250 must be an even integer number of cycles from 64 to
; 65535 (so the rate is exact and the tick phase is the same every slot):
; CLK_HZ a multiple of 62500, from 2 MHz to about 2 GHz. From the tick that
; starts a stop bit to the next SETD 0 is at most 25 slots (50 cycles, a
; dropped status byte included), so T >= 64 cycles keeps frames back to
; back. No checks on the input: the host never sends a stray
; data byte, F7, F4, F5, F9 or FD (TASK.md).
;
; Facts relied on (TASK.md): KT8.1 31250 baud +/- 1 %; KT8.2, KT8.4, KT8.5
; 8-N-1 framing, 10 bits, LSB first; KT8.3, KT8.6 idle high, logical 0 is a
; low (current on) start bit; KT8.7, KT8.8 channel messages 80-EF with one or
; two data bytes 00-7F; KT8.9 system exclusive F0 .. F7; KT8.10 system common
; F1, F2, F3, F6; KT8.11 real-time F8-FF, single bytes, anywhere; KT8.12
; running status (status byte left out when it repeats); KT8.13 F0-F7 cancel
; it, F8-FF leave it (sigrok's midi decoder's rule, unverified in the MIDI
; specification); KT8.14-KT8.16 how the judge's decoders read the line.

        .equ  CLK_HZ, 60000000
        .equ  BAUD, 31250
        .equ  TBIT, CLK_HZ / BAUD           ; cycles per bit
        .assert CLK_HZ % BAUD == 0, "CLK_HZ must be a multiple of 31250"
        .assert TBIT % 2 == 0, "CLK_HZ / 31250 must be even"
        .assert TBIT >= 64, "CLK_HZ too low: under 64 cycles a bit"
        .assert TBIT <= 65535, "CLK_HZ too high for the 16-bit timer"
        .equ  TX, uo5                       ; pin 21

        ; r0 inbox byte, r1 frame shift register, r2 bit count,
        ; r5 bit period, r6 running status (0 = none)
start:  set   TX                ; idle high by cycle 1 (reset level is 0)
        ldw   r5, TBIT
        sett  r5                ; tick every T cycles, never restarted
        ldi   r6, 0             ; running status: none
        waitd 9                 ; idle; the first start bit falls on tick 10

next:   pop   r0                ; next byte (blocks while the inbox is empty)
        cmpi  r0, 0xF8
        bhs   send              ; F8-FF real-time: running status unchanged
        cmpi  r0, 0xF0
        bhs   sys               ; F0-F7: running status none
        cmpi  r0, 0x80
        blo   send              ; data byte
        cmp   r0, r6
        beq   next              ; bound 1 ; repeated channel status: drop it
        mov   r6, r0            ; new running status
        bra   send
sys:    ldi   r6, 0
send:   mov   r1, r0
        ldih  r1, 1             ; r1 = 1 0000000 dddddddd: data bits, then the stop bit
        ldi   r2, 9
        setd  0
        waitd 1                 ; the first tick after the byte is ready
        clr   TX                ; start bit
bit:    shr   r1                ; C = next bit (D0 first, stop bit last)
        waitd 1
        wrc   TX
        djnz  r2, bit
        bra   next              ; stop bit is on the line; T until the next tick
