; arm_itm.s: Keyer as the Serial Wire Output (SWO, NRZ/UART mode) of an ARM
; Cortex-M ITM, transmit only (TASK T2-45).
;
; What it does. For each message from the host it sends, at 115200 baud, one
; 1-byte ITM software packet per text character (header (port << 3) | 1, then
; the character), then at least 128 bit times of idle, then one value packet
; (header (port << 3) | SS, then the s value bytes in inbox order, least
; significant first). sigrok's arm_itm then shows `port: "text"` and
; `port: 0x...`. No sync, timestamp or other packets.
;
; Pins. SWO = uo5 (pin index 21), push-pull. Low from reset until the first
; write, which raises it; high whenever idle. No other pin is touched.
;
; Host interface. Thread 0 only (thread 1 is not started). Inbox, messages
; back to back: port (0..31), n (1..8), n text bytes, s (1, 2 or 4), s value
; bytes, least significant first. The outbox is not used.
;
; Timing. One timer tick per bit: BIT = CLK_HZ / 115200 cycles, rounded to
; nearest. Every pin write is the WRC right after a WAITD, so every edge sits
; a fixed offset after its tick. A frame is 10 bits (start 0, 8 data bits LSB
; first, stop 1) plus one more high bit time, so frame starts are 11 T apart
; inside a message (idle 1 T, at most 10 T allowed, at least 10 T start to
; start). Before the value header the line idles GAP + 1 = 131 bit times
; (at least 128 T needed). The timer is restarted at each message's start,
; so a message that arrives late still starts on a fresh grid. After the
; first rise the line stays high LEAD = 12 ticks plus one more before the
; first start bit (at least 10 T needed).
;
; Limits. Works at 60, 50 and 12 MHz (and any clock that meets the .asserts
; below). A message is sent as its bytes are popped: the host must keep the
; inbox ahead of the line (one byte every 64 cycles is many times faster than
; one byte every 11 bit times). Port is masked to 5 bits; s other than 4 is
; used as the size code directly (1 -> 01, 2 -> 10), so s must be 1, 2 or 4.
;
; TASK.md facts relied on: KT45.1 (header AAAAA0SS), KT45.2 (SS codes),
; KT45.3 (payload LSB first), KT45.4 (bits LSB first), KT45.5, KT45.6 (10-bit
; frame, idle high), KT45.7 (idle between frames), KT45.8 (115200 baud),
; KT45.9 (no sync packets), KT45.10 (128 bit times before the value packet),
; KT45.11 (packet bytes close together), KT45.12, KT45.15, KT45.16.

        .equ CLK_HZ, 60000000
        .equ BAUD, 115200
        .equ BIT, (CLK_HZ + BAUD / 2) / BAUD   ; cycles per bit (one timer tick)
        .equ SWO, 21                           ; uo5
        .equ LEAD, 12                          ; ticks high after the first rise
        .equ GAP, 130                          ; extra idle ticks before the value header

        .assert BIT <= 65535, "CLK_HZ too high for a 16-bit timer period"
        .assert BIT >= 64, "CLK_HZ too low: the bit loop needs more slots per bit"
        ; 9 bit times of rounding error stay within 0.03 T (limit 0.04 T)
        .assert (BIT * BAUD - CLK_HZ) * 900 <= 3 * CLK_HZ, "bit period rounding too coarse"
        .assert (CLK_HZ - BIT * BAUD) * 900 <= 3 * CLK_HZ, "bit period rounding too coarse"

start:
        ldw   r6, BIT
        sett  r6                ; one tick per bit
        set   SWO               ; first change: raise the line (idle high)
        waitd LEAD              ; idle before the first start bit

msg:
        pop   r1                ; port
        pop   r2                ; n (1..8)
        andi  r1, 31
        shl   r1
        shl   r1
        shl   r1
        mov   r7, r1            ; port << 3, for the value header
        ori   r1, 1             ; 1-byte software packet header
        sett  r6                ; fresh tick grid for this message

text:
        mov   r0, r1
        call  send              ; header (port << 3) | 1
        pop   r0
        call  send              ; the character
        djnz  r2, text

        pop   r3                ; s (1, 2 or 4)
        waitd GAP               ; timing: idle before the value packet (KT45.10); the pop above has a byte waiting
        mov   r0, r3
        cmpi  r3, 4
        bne   size
        ldi   r0, 3             ; s = 4 -> SS = 0b11
size:
        or    r0, r7
        call  send              ; header (port << 3) | SS

value:
        pop   r0
        call  send              ; value bytes, least significant first
        djnz  r3, value
        jmp   msg

; send r0[7:0] as one frame plus one extra high bit time. Entered with the
; deadline at the previous bit's tick (or at a SETT); returns at the tick of
; the extra high bit. Uses r0, r4.
send:
        ldih  r0, 3             ; r0 = 0x03bb
        shl   r0                ; bit 0 start (0), bits 8:1 data, bits 10:9 high
        ldi   r4, 11
sbit:
        shr   r0                ; C = next bit
        waitd 1                 ; timing: a pop of the next byte comes between frames; the host keeps the inbox ahead
        wrc   SWO               ; the edge, a fixed offset after the tick
        djnz  r4, sbit
        ret
