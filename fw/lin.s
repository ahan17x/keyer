; lin.s: Keyer as a LIN 2.2A master node (master task and slave task), T2-28.
;
; What it does. For every frame the host queues, thread 0 sends on one line
; the whole frame: break (14 T low), break delimiter (2 T high), sync 0x55,
; the protected identifier (ID with parity bits P0, P1 computed here), the
; N data bytes in the order given, and the checksum (computed here: enhanced,
; over PID and data, for IDs 0 to 59; classic, over data only, for IDs 60 and
; 61). After the checksum's stop bit the checksum byte is pushed to thread 0's
; outbox. The line then goes straight into the next frame's break; after the
; last frame it stays high (thread 0 waits in POP for another frame).
;
; Pins. uo5 (pin index 21, pad 21): the LIN line at logic level, as a
; transceiver's TXD takes it: high recessive (idle), low dominant. Push-pull
; output, driven high as the first instruction. No other pin is used.
;
; Host interface. Thread 0's inbox, per frame: ID (0 to 61), N (1 to 8), then
; N data bytes. Thread 0's outbox: one byte per frame, its checksum. Thread 1
; is not used (left stopped).
;
; Timing. Bit time = CLK_HZ / 19200 rounded (3125 cycles at 60 MHz, 2604 at
; 50 MHz, 104 at 2 MHz), from thread 0's timer. UART framing 8N1, LSB first.
; Each byte is timed from a SETT just before its start bit, so its edges are
; k T (+0 or +1 cycle) after the start bit's falling edge; the gap between
; bytes is a few slots (the pop of the next byte and the checksum add).
; Header is 14 + 2 + 10 + 10 T plus a few slots, the response 10 (N + 1) T
; plus a few slots, the gap between frames under 1 T.
;
; Limits. CLK_HZ from 2 MHz to 60 MHz (asserted below). ID 62 and 63 are not
; checked for (the host never sends them); N is taken as given (1 to 8; N = 0
; would be read as 256). The first frame's ID and N are popped during a 2 T
; high lead-in, so the line is high at least 2 T before the first break
; falls, and the first break falls well under 10 T after cycle 0 when the
; host writes a byte every 64 cycles.
;
; Facts relied on (TASK.md): KT28.1, KT28.2 (rate, tolerance); KT28.3, KT28.4
; (8N1, LSB first); KT28.5, KT28.6 (break 13 T at least, delimiter 1 T at
; least); KT28.7 (sync 0x55); KT28.8, KT28.9 (PID layout and parity);
; KT28.10 (IDs 62, 63 not sent); KT28.11 (1 to 8 data bytes); KT28.12 to
; KT28.15 (checksum: add with carry wrap, invert; enhanced vs classic; the
; 0xE6 example); KT28.16 (header and response maxima); KT28.17 (inter-byte
; space at least 0); KT28.18 (IDs 60, 61 carry 8 bytes); KT28.19 (master
; node sends header and response); KT28.21, KT28.22 (TXD logic level);
; KT28.24 to KT28.27 (how sigrok decodes: uart then lin, break from a
; falling edge, the break's frame error, frame end at idle).

.equ CLK_HZ, 60000000
.equ BAUD, 19200
.equ BIT, (CLK_HZ + BAUD / 2) / BAUD     ; cycles per bit, rounded
.equ TX, 21                              ; uo5
.equ BREAK_T, 14                         ; break length in bit times (>= 13)
.equ DELIM_T, 2                          ; delimiter length in bit times (1 to 9)

.assert CLK_HZ >= 2000000, "LIN firmware needs CLK_HZ of at least 2 MHz"
.assert CLK_HZ <= 60000000, "LIN firmware is checked up to 60 MHz only"
.assert BIT < 65536, "bit time must fit the 16-bit timer period"

; Registers (thread 0):
;   r0 byte being sent, r1 bit counter (txbyte), r2-r4 scratch,
;   r5 data bytes left, r6 checksum sum (16-bit, folded at the end),
;   r7 timer period (one bit time).

start:
        set     TX                      ; idle high first (reset leaves uo5 low)
        ldw     r7, BIT
        sett    r7
        waitd   DELIM_T                 ; lead-in: high for 2 T before the first break

frame:
        pop     r4                      ; ID (0 to 61)
        pop     r5                      ; N (1 to 8)
        ; P0 = ID0 ^ ID1 ^ ID2 ^ ID4, into r2 bit 0
        mov     r2, r4
        mov     r3, r4
        shr     r3                      ; ID >> 1
        xor     r2, r3
        shr     r3                      ; ID >> 2
        xor     r2, r3
        shr     r3
        shr     r3                      ; ID >> 4
        xor     r2, r3
        andi    r2, 1
        ; P1 = not (ID1 ^ ID3 ^ ID4 ^ ID5), into r3 bit 0
        mov     r0, r4
        shr     r0                      ; ID >> 1
        mov     r3, r0
        shr     r0
        shr     r0                      ; ID >> 3
        xor     r3, r0
        shr     r0                      ; ID >> 4
        xor     r3, r0
        shr     r0                      ; ID >> 5
        xor     r3, r0
        xori    r3, 1
        andi    r3, 1
        ; PID = ID | P0 << 6 | P1 << 7, into r0
        shl     r3                      ; P1 << 1
        or      r2, r3                  ; bits 1:0 = P1 P0
        swap    r2                      ; << 8
        shr     r2
        shr     r2                      ; << 6
        mov     r0, r4
        or      r0, r2                  ; r0 = PID
        ; checksum start: PID for IDs 0 to 59 (enhanced), 0 for 60, 61 (classic)
        ldi     r6, 0
        cmpi    r4, 60
        bhs     classic
        mov     r6, r0
classic:
        mov     r4, r0                  ; keep PID in r4

        ; break and delimiter
        sett    r7
        clr     TX
        waitd   BREAK_T
        set     TX
        waitd   DELIM_T

        ldi     r0, 0x55                ; sync
        call    txbyte
        mov     r0, r4                  ; PID
        call    txbyte

data:
        pop     r0                      ; next data byte (queued long before)
        add     r6, r0
        call    txbyte
        dec     r5
        bne     data                    ; bound 8

        ; fold the 16-bit sum twice (end-around carry), then invert
        mov     r2, r6
        swap    r2
        andi    r2, 0xFF
        andi    r6, 0xFF
        add     r6, r2
        mov     r2, r6
        swap    r2
        andi    r2, 0xFF
        andi    r6, 0xFF
        add     r6, r2
        xori    r6, 0xFF
        mov     r0, r6
        call    txbyte
        push    r6                      ; checksum to the outbox
        jmp     frame

; txbyte: send r0[7:0] as 8N1, LSB first, timed from a fresh SETT.
; Uses r0, r1; ends after the stop bit's full bit time.
txbyte:
        sett    r7
        clr     TX                      ; start bit
        ldi     r1, 8
        shr     r0                      ; C = bit 0
txbit:
        waitd   1
        wrc     TX
        shr     r0
        djnz    r1, txbit
        waitd   1
        set     TX                      ; stop bit
        waitd   1
        ret
