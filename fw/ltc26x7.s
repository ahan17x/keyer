; ltc26x7.s: Keyer as the I2C master of an LTC2607 dual DAC (TASK T2-49).
;
; What it does. Thread 0 sends one LTC2607 Write Word Protocol frame per 4
; inbox bytes (KT49.3, KT49.6): START, address byte (A << 1) | 0 (KT49.12),
; command byte C, data MSB, data LSB, each followed by a ninth (ACK) clock
; in which it releases SDA (KT49.11, KT49.13), then STOP: 36 SCL pulses.
; Every byte is sent whatever the ACK slots read (KT49.14 allows STOP on a
; NACK; the task asks for the whole frame). After the STOP it pushes one
; byte to thread 0's outbox with the four ACK slots.
;
; Pins. SCL = uio4 (pin 4), SDA = uio5 (pin 5), both open-drain (OD):
; neither is ever driven high (KT49.15). The pads idle high on the pull-ups
; from reset and OD releases them, so setup makes no edge. Bytes MSB first,
; SDA changes only while SCL is low (KT49.10). No clock stretching is
; awaited: the LTC2607 never drives SCL (KT49.2). No repeated START.
;
; Host interface. Thread 0 inbox, 4 bytes per frame in order: A (7-bit
; slave address, bit 7 = 0), C (command/DAC byte), MSB, LSB; sent as
; given. Thread 0 outbox, one byte per frame after its STOP: bit 3 = SDA in
; the ACK clock of the address byte, bit 2 = of C, bit 1 = of MSB, bit 0 =
; of LSB (1 = NACK, SDA high), bits 7:4 = 0. The ACK level is sampled 2
; cycles after the SCL rise of the ninth clock (KT49.10).
; All 4 bytes of a frame are popped before its START, so no SCL low waits
; on the host.
;
; Timing (Standard-mode, KT49.16 to KT49.25). The thread timer ticks every
; HALF cycles, HALF = CLK_HZ / 200000 + 2 rounded down to even (302 at
; 60 MHz, 252 at 50 MHz; even so every tick falls on a thread-0 slot at the
; same phase). Every SCL edge is the first instruction after a WAITD 1, so
; SCL high = SCL low = HALF cycles: period 2 * HALF >= 10 us (99.3 kHz at
; 60 MHz, 99.2 kHz at 50 MHz), tLOW >= 4.7 us, tHIGH >= 4.0 us. SDA changes
; 2 slots (4 cycles) after the SCL fall (tVD;DAT <= 3.45 us) and HALF - 4
; cycles before the rise (tSU;DAT >= 250 ns). tHD;STA = HALF - 2 cycles
; (START is one slot after SETT), tSU;STO = HALF, tBUF >= HALF.
;
; Limits. CLK_HZ from 8 MHz (assert below; 4 cycles must stay within
; tVD;DAT and every path between two WAITDs within HALF / 2 slots) up to
; 13.1 GHz (HALF fits 16 bits). Thread 1 is not used. Frames are sent back
; to back as long as the host keeps the inbox fed; one frame takes about
; 38 SCL half-periods' worth of ticks plus STOP/START: 76 * HALF + a few
; cycles (about 381 us at 60 MHz).
;
; TASK.md facts relied on: KT49.2, KT49.3, KT49.4 (addresses are sent as
; given), KT49.5 (C is sent as given), KT49.6, KT49.7 (slave ACK window,
; sampled inside it), KT49.9 to KT49.16, KT49.17 to KT49.24 (timing),
; KT49.25.

        .equ CLK_HZ, 60000000
        .equ SCL, 4                     ; uio4
        .equ SDA, 5                     ; uio5
        .equ HALF, (CLK_HZ / 200000 + 2) & ~1

        .assert CLK_HZ >= 8000000, "below 8 MHz the SDA change after an SCL fall and the loop no longer fit"
        .assert HALF < 65536, "HALF must fit in 16 bits"
        .assert HALF * 2 * 100000 >= CLK_HZ, "SCL period below 10 us"

        .org 0
reset:
        od      SCL                     ; open-drain, released (pad stays high)
        od      SDA

frame:
        pop     r1                      ; A
        pop     r2                      ; C
        pop     r3                      ; data MSB
        pop     r4                      ; data LSB
        ldi     r7, 0                   ; ACK slots
        shl     r1                      ; (A << 1) | 0: write
        ldw     r0, HALF
        sett    r0                      ; tick every HALF cycles from here
        clr     SDA                     ; START: SDA falls while SCL is high

        mov     r5, r1
        call    sendbyte
        mov     r5, r2
        call    sendbyte
        mov     r5, r3
        call    sendbyte
        mov     r5, r4
        call    sendbyte

        waitd   1
        clr     SCL                     ; fall after the 36th pulse
        clr     SDA                     ; SDA low for the STOP
        waitd   1
        set     SCL                     ; SCL back high (not a pulse: it stays high)
        waitd   1                       ; tSU;STO
        set     SDA                     ; STOP: SDA rises while SCL is high
        push    r7                      ; ACK slots, bits 3:0 = A, C, MSB, LSB
        waitd   1                       ; timing: tBUF; the PUSH may wait on a full outbox, which only lengthens the bus-free time
        jmp     frame

; sendbyte: send r5[7:0] MSB first, then the ACK clock. On entry SCL is high
; (after START or in the previous ACK clock) and the next tick is the SCL
; fall. Returns with SCL high in the ninth clock and the ACK slot (SDA at
; its rise, 1 = NACK) shifted into r7 bit 0.
sendbyte:
        swap    r5                      ; byte to bits 15:8
        ldi     r6, 8
sb_bit:
        waitd   1
        clr     SCL                     ; SCL fall
        shl     r5                      ; C = next bit
        wrc     SDA                     ; data, 4 cycles after the fall
        waitd   1
        set     SCL                     ; SCL rise: the bit is read
        djnz    r6, sb_bit
        waitd   1
        clr     SCL                     ; fall after the eighth bit
        set     SDA                     ; release SDA for the ACK
        waitd   1
        set     SCL                     ; ninth rise
        nop                             ; the read below then sees the pad 2 cycles after the rise
        rdc     SDA                     ; C = SDA in the ninth clock, SCL high
        rcl     r7                      ; into the ACK slots
        ret
