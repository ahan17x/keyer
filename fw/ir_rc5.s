; ir_rc5.s: Philips RC-5 infrared remote control (task 19), thread 0 only.
;
; What it does: sends RC-5 frames as the demodulated line an IR receiver
; module gives (no 36 kHz carrier). A frame is 14 bits, MSB first:
; S1 = 1, S2 = 1, T, address A4..A0, command C5..C0 (K19.1), biphase
; coded with the receiver's polarity: a 1 is high then low, a 0 low then
; high; the line idles high (K19.2). A half-bit is H = 2 Q, Q = CLK_HZ / 2250
; cycles rounded (H = 888.9 us, K19.3); the timer ticks every Q and every edge is placed
; by WAITD on that tick grid. Frames start 128 half-bits (64 bit times,
; K19.4) apart, start to start, when the next one is already waiting; a
; frame whose bytes arrive later starts within about one half-bit of its
; second byte (the grid is re-anchored then). T comes from the host (K19.5).
;
; Pins: uo5 (pin 21) only, active low: low while a burst would be on, high
; when idle. Set high in the first slot after start. No other pin is used.
;
; Host interface (thread 0):
;   inbox:  two bytes a frame. Byte 0: bit 5 = T, bits 4:0 = address.
;           Byte 1: command, 0 to 63. Bits 7:6 of both are ignored.
;   outbox: byte 1 (the command byte, as received) is pushed half a
;           half-bit after the frame's last half-bit has ended and uo5 is
;           high again (27.5 H after the S1 mid edge).
;
; Limits: the outbox push is non-blocking (PUSHNB): if the host leaves 16
; bytes unread, further command bytes are dropped rather than delaying the
; frames. Edge timing is exact to the timer tick: Q is rounded to whole
; cycles (60 MHz: 26667, H = 53334, +0.001%; 50 MHz: 22222, H = 44444,
; -0.001%; 250 kHz: 111, H = 222, -0.1%), plus at most one cycle of slot
; phase per edge. CLK_HZ must give 32 <= Q <= 65535 (the .assert lines),
; about 72 kHz to 147 MHz. The first frame's S1 mid edge comes 3 or 4
; ticks (1.5 to 2 half-bits) after its second byte is popped, and never
; earlier than 3 half-bits (2.667 ms) after the start, when uo5 rises from
; its reset level: an edge-spacing decoder that sees that rise (as sigrok's
; ir_rc5 does on a recording that begins at reset) must find it more than
; 2.5 half-bits before S1's mid edge, or it takes the rise for S1. With all
; bytes in the inbox at the start, S1's mid edge is at 3 H = 2.667 ms
; (limit 3.556 ms).
;
; Facts relied on (TASK.md ids): K19.1 frame layout, K19.2 biphase coding
; and polarity on uo5, K19.3 the half-bit H = 1/1125 s, K19.4 the 64
; bit-time repetition, K19.5 T chosen by the host.

        .equ    CLK_HZ, 60000000
        .equ    Q, (CLK_HZ + 1125) / 2250       ; timer tick: half a half-bit, cycles (K19.3: H = 2 Q)
        .assert Q <= 65535, "Q does not fit the 16-bit timer period"
        .assert Q >= 32, "CLK_HZ too low: a tick must leave room for the loop"
        .equ    GAP, 256 - 56 - 1 - 2           ; ticks from the push to the tick two before the next start (K19.4: 128 H = 256 Q)
        .equ    TX, uo5                         ; pin 21

start:  set     TX                      ; idle high
        ldw     r7, Q
        sett    r7                      ; one tick per quarter bit, NOW = DEADLINE = 0
        waitd   2                       ; one half-bit: the first S1 mid edge comes 3 H after the start
                                        ; rise, beyond a decoder's long gap (2.5 H), so that rise is no S1

next:   pop     r0                      ; byte 0: T, address
        pop     r4                      ; byte 1: command (pushed back later)
        andi    r0, 0x3F
        ori     r0, 0xC0                ; S1 = S2 = 1 above T and the address
        swap    r0                      ; S1 S2 T A4..A0 in bits 15:8
        mov     r1, r4
        andi    r1, 0x3F
        shl     r1
        shl     r1                      ; C5..C0 in bits 7:2
        or      r1, r0                  ; the 14 frame bits in bits 15:2, MSB first
        mov     r2, r1
        not     r2                      ; second-half levels
        ldi     r3, 14
        setd    0                       ; DEADLINE = NOW: F - 2 on the grid when not late, else re-anchored

bit:    shl     r1                      ; C = bit
        waitd   2
        wrc     TX                      ; first half (tick F + 4i): the bit's level
        shl     r2                      ; C = not bit
        waitd   2
        wrc     TX                      ; second half (F + 4i + 2): the inverse
        djnz    r3, bit
        waitd   2
        set     TX                      ; F + 56: the last half-bit has ended, back to idle
        waitd   1                       ; F + 57: half a half-bit later
        pushnb  r4                      ; command byte to the host
        waitd   GAP                     ; to F + 254, two ticks before the next start
        jmp     next
