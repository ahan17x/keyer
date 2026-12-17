; sbus_futaba.s: Keyer as the S.BUS output of an R/C receiver (T2-23).
;
; What it does: for every message in thread 0's inbox, sends one 25-byte
; S.BUS frame on uo5: 0x0F, 22 bytes holding channels 1 to 16 (11 bits each,
; one 176-bit string, least significant bit first), the flag byte, 0x00
; (KT23.6, KT23.7). Bytes are UART 100000 bit/s (KT23.3), 8E2: start, 8 data
; bits LSB first, even parity, two stop bits (KT23.4), inverted on the wire
; (KT23.5: logic 1 is low, idle low, start bit high). The 25 bytes go back
; to back, a start bit every 12 bit times (a frame takes 3 ms, KT23.8);
; frames start 700 bit times (7 ms, KT23.9) apart. With no message waiting
; it sends nothing and uo5 stays low; a message that comes late starts its
; frame on the next bit tick and the 7 ms grid restarts from there.
;
; Pins: uo5 (pin 21), the S.BUS line, output, push-pull, low at idle (it is
; 0 from reset). No other pin is used.
;
; Host interface (thread 0 only): inbox, one message per frame:
;   byte 0 = (n - 1) << 4 | F; F = flag byte bits 3:0 (bit 0 channel 17,
;   bit 1 channel 18, bit 2 frame lost, bit 3 failsafe), n = 1..16 channel
;   values that follow, each two bytes little-endian, 0..2047 (bits 15:11
;   ignored: masked by the 11-bit packing). Channels n+1..16 are sent as
;   1024. The outbox is not used.
;
; Timing: every edge is placed by the thread timer (period = one bit time,
; CLK_HZ / 100000 cycles: 600 at 60 MHz, 500 at 50 MHz, 100 at 10 MHz) with
; one WAITD per bit, and every pin write directly follows its WAITD, so all
; edges sit at the same offset from a tick.
;
; Limits: channel bytes are popped while the frame is on the wire (two bytes
; per 11 bits, about 110 us apart); the host must keep the rest of a
; message coming faster than that, or the line stalls inside a byte. There
; is no RAM, so a frame is never buffered whole. Values above 2047 are
; truncated to 11 bits. CLK_HZ must be within 0.5 % of a multiple of
; 100 kHz and at least 6 MHz (60 cycles a bit for the loop).
;
; Facts relied on (TASK.md, all from hobbyist reverse engineering,
; unverified): KT23.1, KT23.2 (what the line is, 16 channels), KT23.3
; (100000 bit/s), KT23.4 (8E2), KT23.5 (inverted), KT23.6 (25-byte frame,
; layout), KT23.7 (flag byte), KT23.8 (back-to-back bytes, 3 ms frame),
; KT23.9 (7 ms frame interval), KT23.11 (value range), KT23.12 (what the
; decoder warns about: no stray bytes, flag bits 7:4 zero).

.equ CLK_HZ, 60000000
.equ BAUD, 100000
.equ BIT, (CLK_HZ + BAUD / 2) / BAUD      ; cycles per bit
.equ TX, 21                               ; uo5
.equ FRAME_TICKS, 700                     ; 7 ms in bit times (KT23.9)
.equ BYTES_TICKS, 25 * 12                 ; 3 ms frame (KT23.8)
.equ GAP1, (FRAME_TICKS - BYTES_TICKS) / 2
.equ GAP2, FRAME_TICKS - BYTES_TICKS - GAP1
.equ LASTCHUNK, 19                        ; chunk index after the footer

.assert BIT >= 60, "CLK_HZ too low: the bit loop needs 60 cycles a bit"
.assert (CLK_HZ - BIT * BAUD) * 200 <= CLK_HZ, "CLK_HZ more than 0.5 % off a multiple of 100 kHz"
.assert (BIT * BAUD - CLK_HZ) * 200 <= CLK_HZ, "CLK_HZ more than 0.5 % off a multiple of 100 kHz"
.assert GAP1 <= 255, "gap too long for WAITD"
.assert GAP2 <= 255, "gap too long for WAITD"

; Registers
;   r0 scratch (the bit being sent)
;   r1 bits still to send of the current chunk (header, a channel, flags,
;      footer), shifted right one bit per data bit
;   r2 bits left in the current chunk
;   r3 channel values still to pop from the inbox
;   r4 chunk index: 0 header, 1..16 channels, 17 flags, 18 footer, 19 done
;   r5 parity of the byte being sent
;   r6 data bits left in the byte
;   r7 flag byte (cleared once it has been loaded, so chunk 18 is 0x00)

start:
        clr     TX                  ; idle (already 0 from reset)
        ldw     r0, BIT
        sett    r0                  ; NOW = DEADLINE = 0, one tick per bit
frame:
        pop     r7                  ; message header; blocks: nothing to send
        setd    0                   ; on time: no change; late: restart the grid
        mov     r3, r7
        shr     r3
        shr     r3
        shr     r3
        shr     r3
        inc     r3                  ; n = channels in the message
        andi    r7, 15              ; flag byte, bits 7:4 zero
        ldi     r1, 0x0F            ; chunk 0: the header byte
        ldi     r2, 8
        ldi     r4, 0
byte:
        waitd   1
        set     TX                  ; start bit (logic 0: high)
        ldi     r6, 8
        ldi     r5, 0
dbit:
        mov     r0, r1
        andi    r0, 1               ; data bit
        xor     r5, r0              ; running even parity
        xori    r0, 1               ; inverted line
        waitd   1                   ; timing: pop in loadch takes a byte the host queued ahead
        outr    TX, r0              ; data bit
        shr     r1
        dec     r2
        bne     nold
        call    loadch              ; next chunk: a channel, the flags or the footer
nold:
        djnz    r6, dbit
        xori    r5, 1               ; parity bit, inverted
        waitd   1                   ; timing: pop in loadch takes a byte the host queued ahead
        outr    TX, r5              ; parity
        waitd   1
        clr     TX                  ; stop bit 1 (logic 1: low)
        waitd   1                   ; stop bit 2: the line stays low
        cmpi    r4, LASTCHUNK
        bne     byte                ; bound 25
        waitd   GAP1                ; idle to the next 7 ms slot
        waitd   GAP2
        jmp     frame

; loadch: load the next chunk into r1/r2. Called after the last bit of a
; chunk was put on the line, one bit time before the next edge.
loadch:
        inc     r4
        cmpi    r4, 17
        bcc     notch               ; r4 >= 17: flags, footer, or past the end
        ldi     r2, 11
        cmpi    r3, 0
        beq     dflt                ; channel not in the message: 1024
        dec     r3
        pop     r1                  ; value bits 7:0
        pop     r0                  ; value bits 15:8
        swap    r0
        or      r1, r0
        ret
dflt:
        ldw     r1, 1024
        ret
notch:
        mov     r1, r7              ; chunk 17: flags; 18 and later: 0x00
        ldi     r7, 0
        ldi     r2, 8
        ret
