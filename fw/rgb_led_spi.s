; rgb_led_spi.s: Keyer drives a WS2801 RGB LED string (TASK T2-47).
;
; What it does. Thread 0 takes frames from its inbox and clocks them out
; on a two-wire SPI line (clock and data, no chip select), SPI mode 0,
; MSB first: each frame is 24 x N bits, red, green, blue per LED, first
; LED first. SCK idles low, MOSI changes after SCK's falling edge and is
; sampled by the WS2801 on the rising edge. SCK runs at 100 kHz: every
; high and every low phase inside a frame is CLK_HZ / 200000 cycles
; (5 us). After a frame SCK stays low for GAP_TICKS half periods (505 us,
; more than the 500 us that latches the string), then N is pushed to the
; outbox, then the next frame is taken. Before the first frame SCK is held
; low for the same 505 us from reset, which resets a string left
; mid-frame.
;
; Pins. SCK = uo[5] (pin 21), MOSI = uo[6] (pin 22). Both 0 at reset;
; nothing else is driven.
;
; Host interface (thread 0 only; thread 1 is not used).
;   Inbox:  a count byte N (1 to 255; N = 0 is not allowed), then 3N bytes
;           R, G, B of LED 1, LED 2, ... Popped as they are sent, so a
;           frame may be longer than the 16-entry inbox.
;   Outbox: the byte N, once per frame, pushed after SCK has been low for
;           more than 500 us since the frame's last falling edge and before
;           the next frame's first rising edge.
;
; Constraints. CLK_HZ must make CLK_HZ / 200000 an even number of cycles
; of at least 40 (the in-frame work fits in 20 slots) and give a gap of at
; most 255 ticks (asserted below). Inside a frame the next byte must be in
; the inbox when the previous one ends (the host refills one byte per 64
; cycles; a byte lasts 16 half periods). Between frames, a host that is
; slow to send the next frame only lengthens the low gap. Uses r3 to r7,
; the thread-0 timer, 30 words at every clock.
;
; TASK.md facts relied on: KT47.1 (rising-edge sampling), KT47.2 (latch
; after more than 500 us low), KT47.3 and KT47.4 (24 bits per LED, R G B,
; MSB first), KT47.5 (clock at most 25 MHz: 100 kHz here), KT47.6 (clock
; idles low, data changes at the falling edge, low more than 500 us before
; data), KT47.7 (no datasheet setup/hold: rules 2 and 5 margins used),
; KT47.8 (exactly 8 bits per byte, no extra SCK edges), KT47.9 (mode 0).

        .equ CLK_HZ, 60000000

        .equ SCK,  21                       ; uo[5]
        .equ MOSI, 22                       ; uo[6]

        .equ HALF, CLK_HZ / 200000          ; cycles per SCK half period (5 us)
        .equ LATCH, CLK_HZ / 2000           ; 500 us in cycles
        .equ GAP_TICKS, LATCH / HALF + 1    ; more than 500 us, in half periods

        .assert HALF >= 40, "CLK_HZ too low for the 5 us half period loop"
        .assert HALF % 2 == 0, "the half period must be an even number of cycles"
        .assert HALF <= 65535, "half period does not fit the timer"
        .assert GAP_TICKS * HALF > LATCH, "latch gap must exceed 500 us"
        .assert GAP_TICKS <= 255, "latch gap does not fit WAITD"

start:
        clr     SCK
        ldw     r7, HALF
        sett    r7                          ; SCK low from reset ...
        waitd   GAP_TICKS                   ; ... for more than 500 us (rule 1)

frame:
        pop     r6                          ; N
        mov     r5, r6
        add     r5, r6
        add     r5, r6                      ; r5 = 3N bytes to send
        pop     r4                          ; first byte (red of LED 1)
        swap    r4                          ; data in bits 15:8, MSB first out of SHL
        ldi     r3, 8
        sett    r7                          ; restart the half-period grid
        shl     r4
        wrc     MOSI                        ; first bit, a full half period before the rise

lowend:
        waitd   1                           ; timing: the host keeps the inbox ahead of the line (one byte per 64 cycles, a byte is sent in 16 half periods)
        set     SCK                         ; rising edge: the WS2801 samples MOSI
        waitd   1
        clr     SCK                         ; falling edge
        djnz    r3, nextbit
        djnz    r5, nextbyte
        waitd   GAP_TICKS                   ; SCK low more than 500 us: string latches
        push    r6                          ; report the frame sent
        bra     frame

nextbyte:
        pop     r4                          ; next byte (popped as it is sent)
        swap    r4
        ldi     r3, 8
nextbit:
        shl     r4                          ; C = next bit, MSB first
        wrc     MOSI                        ; MOSI changes while SCK is low
        bra     lowend                      ; the branch comes before the wait: SET follows WAITD directly
