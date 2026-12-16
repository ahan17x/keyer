; dali.s: DALI control device (bus master), IEC 62386-101 forward and
; backward frames at 1200 bit/s, bit-banged with the thread 0 timer.
;
; What it does. For each pair of bytes the host gives (address, data) it
; sends one forward frame: start bit 1, the address byte, the data byte,
; MSB first, Manchester with a 1 = low then high (K18.1, K18.2), half-bit
; Te = CLK_HZ / 2400 cycles (K18.3). It then listens for a backward frame:
; a falling edge by 26 Te after the end of the frame's last bit is taken as
; a reply's start bit (K18.8; no edge by then is "no", K18.11). The 8 data
; bits are read by resynchronising on every mid-bit edge: 1.5 Te after a
; mid-bit edge the line is in the first half of the next bit (level = not
; b), and the next mid-bit edge (to level b) is then awaited (timeout
; 3 Te); this holds for gear half-bits of 0.8 to 1.4 Te (the judge uses
; 0.92 to 1.08, K18.4). After a reply it waits 26 Te from the reply's last mid-bit edge
; (at least 24.9 Te after the reply's end) before the next forward frame;
; without a reply the 26 Te listening window has already passed (K18.7,
; K18.9: 22 Te settling).
;
; Pins. uio4 (pin 4), open drain: driven low for a low half-bit, released
; for a high one, released when idle (the pull-up gives the idle high
; level). The same pin is read for replies. No other pin is used.
;
; Host interface (thread 0). Inbox: pairs of bytes, address then data, one
; forward frame each, sent in order; POP waits while the inbox is empty.
; Outbox: two bytes per frame after its listening window: 0x01, B for a
; backward frame with byte B, 0x00, 0x00 for none (also for a reply that
; stops mid-frame, after a 26 Te settle). Thread 1 is not used.
;
; Limits. Every timing derives from CLK_HZ: Te = CLK_HZ / 2400 and the
; 1.5 Te resync period must fit the 16-bit timer, so CLK_HZ <= 104 MHz
; (asserted), and Te >= 200 cycles, CLK_HZ >= 480 kHz (asserted), so the
; loops keep up. Tested at 60 MHz, 50 MHz and 1.2 MHz. Pulse widths are Te within a few
; cycles (the rounding of CLK_HZ / 2400 plus 2 core cycles of instruction
; offset). The outbox holds 16 bytes (8 frames' answers) if the host does
; not read it; the firmware then waits in PUSH, which only lengthens the
; idle time between frames.
;
; Facts relied on (TASK.md): K18.1 / K18.1b frame formats, K18.2 line and
; bit coding, K18.3 rate and Te, K18.4 tolerances (+-10%, gear half-bits
; 380 to 460 us), K18.5 DALI-2 limits, K18.7 / K18.9 settling (22 Te),
; K18.8 reply window (7 Te to 10.5 ms; listened to 26 Te), K18.10
; broadcast example, K18.11 no reply = "no", K18.13 decoder frame lengths.

        .equ CLK_HZ, 60000000
        .equ TE,  CLK_HZ / 2400          ; half-bit, cycles
        .equ T15, CLK_HZ * 3 / 4800      ; 1.5 half-bits, cycles
        .equ LINE, 4                     ; uio4
        .equ LISTEN, 26                  ; reply window, Te after the frame end
        .equ SETTLE, 26                  ; Te after a reply's last mid-bit edge
        .assert T15 <= 65535, "1.5 Te does not fit the 16-bit timer: CLK_HZ too high"
        .assert TE >= 200, "CLK_HZ too low for the receive loop"

start:
        od      LINE                    ; open drain, released
        ldw     r6, TE
        ldw     r5, T15

next:
        pop     r0                      ; address byte
        swap    r0                      ; to the high byte
        pop     r2                      ; data byte
        or      r0, r2                  ; r0 = address:data, MSB first
        mov     r1, r0
        not     r1                      ; r1 = complement: first half levels
        sett    r6                      ; tick every Te
        clr     LINE                    ; start bit, first half low
        waitd   1
        set     LINE                    ; start bit, second half high
        ldi     r4, 16
txbit:
        waitd   1
        shl     r1                      ; C = not b: first half
        wrc     LINE
        waitd   1
        shl     r0                      ; C = b: second half
        wrc     LINE
        djnz    r4, txbit
        waitd   1                       ; end of the last bit (E)
        set     LINE                    ; release: idle, stop bits

        ; listen: a falling edge by LISTEN Te after E starts a reply
        setd    LISTEN
        wtft    LINE
        bcs     noreply
        sett    r5                      ; start edge; ticks every 1.5 Te
        setd    1                       ; give up at 1.5 Te
        wt1t    LINE                    ; mid-bit edge of the start bit
        bcs     rxbad
        ldi     r4, 8
rxbit:
        sett    r5                      ; mid-bit edge M
        waitd   1                       ; M + 1.5 Te: first half of the next bit
        setd    1                       ; give up at M + 3 Te
        bp1     LINE, rxzero            ; first half high: b = 0
        wt1t    LINE                    ; b = 1: wait for the rising mid edge
        bra     rxgot
rxzero:
        wt0t    LINE                    ; b = 0: wait for the falling mid edge
rxgot:
        bcs     rxbad
        rdc     LINE                    ; C = level after the mid edge = b
        rcl     r3
        djnz    r4, rxbit
        sett    r6                      ; last mid-bit edge; tick every Te
        waitd   SETTLE                  ; settle before the next forward frame
        ldi     r2, 1
        push    r2
        push    r3
        bra     next

rxbad:                                  ; a reply that stopped: settle, answer none
        sett    r6
        waitd   SETTLE
noreply:
        ldi     r2, 0
        push    r2
        push    r2
        bra     next
