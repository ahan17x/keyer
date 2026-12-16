; caliper.s: Keyer as the data port of a cheap ("Chinese") digital caliper.
;
; What it does: thread 0 takes 24-bit readings from its inbox and clocks
; each one out once, in order, as a 24-bit packet, least significant bit
; first (K14.1): per bit CLK falls, DATA takes the bit, CLK rises; the
; receiver samples DATA at the CLK rising edge (K14.6). The firmware does
; not interpret the bits (bits 0-15 magnitude, bit 20 sign, bit 23 inch:
; K14.4, K14.5, K14.6); all 24 are sent as given. It only transmits.
;
; Pins: CLK = uio4, DATA = uio5, both push-pull. CLK is SET before its
;   driver is enabled, so it reads high from reset (pull-up) to the end and
;   idles high with no edges between packets (K14.6). DATA idles at the
;   level of the last bit sent (high before the first packet).
;
; Host interface (thread 0): inbox, 3 bytes per reading, least significant
;   byte first (b0 = W[7:0], b1 = W[15:8], b2 = W[23:16]). Outbox unused.
;   Thread 1 is not used.
;
; Timing (timer tick = half a bit = HALF_US us, from CLK_HZ):
;   bit period 2 ticks = 12.0 us (83.3 kHz; K14.2 90 kHz nominal, 77 kHz
;   seen), CLK low 6.0 us, CLK high 6.0 us. DATA changes 2 cycles after
;   each CLK fall, so about 6 us from both neighbouring CLK rising edges.
;   Packet start to next packet start (first CLK fall) with the next bytes
;   waiting: GAP_TICKS ticks + 7 slots = 20.1 ms + 14 cycles (K14.3, fast
;   mode about 20 ms). First CLK fall 1 tick (6 us) + a few slots after the
;   third byte of a reading is in the inbox. A reading whose bytes arrive
;   late is sent when its third byte arrives, never sooner than 20.1 ms
;   after the previous packet start.
;
; Limits: CLK_HZ from 2 MHz up (the .asserts below); the tick is rounded to
;   whole cycles (exact at 50 and 60 MHz: 300 and 360 cycles).
;
; Facts relied on (TASK.md): K14.1 LSB first, K14.2 clock rate, K14.3
;   20 ms spacing, K14.6 sampling at CLK rise, CLK idle high, 10 ms timeout
;   with a part packet (a packet here lasts 288 us).

        .equ  CLK_HZ, 60000000
        .equ  CLK, uio4
        .equ  DATA, uio5
        .equ  HALF_US, 6                                    ; half a bit, us
        .equ  HALF, (CLK_HZ * HALF_US + 500000) / 1000000   ; cycles per tick
        .equ  GAP_TICKS, 3350                               ; 20.1 ms in 6 us ticks
        .equ  BIT_TICKS, 48                                 ; 24 bits x 2 ticks
        .equ  LONG, GAP_TICKS - BIT_TICKS                   ; ticks from the last rise
        .equ  CHUNKS, LONG / 250
        .equ  REST, LONG % 250

        .assert CLK_HZ >= 2000000, "CLK_HZ below 2 MHz: loop too slow for a 6 us tick"
        .assert HALF <= 65535, "tick does not fit the 16-bit timer period"
        .assert CHUNKS >= 1, "gap too short"

start:  set   CLK               ; output register high first (CLK never low)
        oen   CLK               ; then drive it
        set   DATA
        oen   DATA
        ldw   r7, HALF          ; timer period: half a bit

next:   pop   r0                ; b0 = W[7:0]
        pop   r2                ; b1 = W[15:8]
        swap  r2                ; r2 = b1 << 8
        or    r0, r2            ; r0 = W[15:0]
        pop   r1                ; r1 = W[23:16]
        sett  r7                ; packet anchor: tick 1 is the first CLK fall
        ldi   r3, 24
bit:    shr   r1                ; shift r1:r0 right, C = next bit (LSB first)
        rcr   r0
        waitd 1                 ; tick 2i+1
        clr   CLK               ; CLK falls
        wrc   DATA              ; DATA takes the bit
        waitd 1                 ; tick 2i+2
        set   CLK               ; CLK rises: the receiver samples DATA
        djnz  r3, bit
        ldi   r4, CHUNKS        ; wait out the rest of the 20.1 ms
gap:    waitd 250
        djnz  r4, gap
        waitd REST
        jmp   next              ; next reading (POP waits if none yet)
