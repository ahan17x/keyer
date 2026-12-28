; xpressnet: a Lenz XpressNet device (a computer interface) on an RS-485
; transceiver. Thread 0 does everything; thread 1 is not used.
;
; What it does
;   Receives the 9-bit characters of the bus at 62.5 kbit/s. A call byte
;   (ninth bit 1, even parity) for this device or for all opens a message,
;   which goes to the outbox byte by byte with a verdict at the end. A normal
;   inquiry is answered with the oldest request of the inbox, one a window,
;   its X-Or byte added here; a request for acknowledgement with 20 20.
;   Everything else on the bus is ignored.
;
; Pins
;   ui3 (11)  RXD  receiver output, 1 = idle and mark
;   uo5 (21)  TXD  driver input, 1 = mark; set to 1 before DE ever rises
;   uo6 (22)  DE   driver enable, 1 = this device drives the bus
;
; Host interface (inbox and outbox of thread 0)
;   inbox:   the address ga (1 to 31) once, then requests, each the header and
;            its N = header[3:0] data bytes, without the X-Or byte.
;   outbox:  pairs tag, value: 1, call byte; 0, packet byte (header, data,
;            X-Or); 2, end: 0 X-Or right, 1 X-Or wrong, 2 message cut.
;
; Timing (one timer tick = half a bit = 8 us; tick 0 = start edge of the call)
;   A character is sampled in the middle of each bit, up to the ninth bit at
;   tick 19; the stop bit is not sampled. DE rises at tick 24 (192 us) and the
;   first start bit falls at tick 25 (200 us). The call's stop bit ends 173.4
;   to 178.7 us after its start edge (22 ticks +-1.5 %), so the reply starts 21
;   to 27 us after it (0 to 80 allowed). Characters are sent back to back
;   (under 1 us idle), and DE falls right after the last stop bit.
;
; Limits
;   - Requests stay in the inbox until their window and are sent from there: a
;     request whose header is in the inbox at a window goes out in it, and the
;     host has the time of a character to supply each next byte.
;   - A full outbox holds the thread (PUSH). Within one message the host keeps
;     up if it takes a byte in 86 us. At 83 us a byte (2000 cycles at 24 MHz)
;     the 16 bytes of the outbox still take 9 call bytes for all in a row, or
;     9 back-to-back messages with N = 1; characters after that may be lost.
;   - CLK_HZ must be a multiple of 125000 for an exact bit time.
;
; TASK.md facts used: KR26.1 to .6, .9 to .13, .15 to .18, .20 to .22.

.equ CLK_HZ, 60000000
.equ HALF, CLK_HZ / 125000      ; cycles in half a bit, 8 us
.assert HALF * 125000 == CLK_HZ, "CLK_HZ must be a multiple of 125000"
.assert HALF >= 80, "CLK_HZ must be at least 10 MHz"
.assert HALF <= 65535, "CLK_HZ too high for the timer"

.equ RXD, ui3
.equ TXD, uo5
.equ DE, uo6
.equ HDR, 0x80                  ; r1: the next packet byte is the header

; r0 character           r1 packet bytes still to come (0: no message; HDR)
; r2 running X-Or        r3 ga
; r4, r7 scratch         r5 loop count        r6 HALF

        set   TXD               ; mark, long before DE rises
        ldw   r6, HALF
        ldi   r1, 0
        pop   r3                ; the address

; ---- receive one character ----
next:   wt1   RXD               ; the stop bit of the last character, or idle
        wt0   RXD               ; the start bit; by level, so that a character
                                ; is still taken if a PUSH held the thread
        sett  r6
        waitd 1                 ; the middle of the start bit
        bp1   RXD, next         ; a spike, no start bit
        ldi   r5, 9
rxbit:  waitd 2
        rdc   RXD
        rcr   r0
        djnz  r5, rxbit
        shl   r0                ; C = ninth bit, r0[15:8] = the byte
        swap  r0
        andi  r0, 0xFF
        bcs   call

; ---- ninth bit 0: a packet byte, if a message is open ----
        cmpi  r1, 0
        beq   next
        ldi   r4, 0
        push  r4
        push  r0
        cmpi  r1, HDR
        bne   body
        mov   r2, r0
        mov   r1, r0
        andi  r1, 15
        addi  r1, 1             ; N data bytes and the X-Or byte
        bra   next
body:   xor   r2, r0
        addi  r1, -1
        bne   next
        ldi   r4, 2             ; the X-Or byte was the last one
        push  r4
        cmpi  r2, 0
        beq   good
        ldi   r2, 1
good:   push  r2
        bra   next

; ---- ninth bit 1: a call byte ----
call:   cmpi  r1, 0
        beq   parity
        ldi   r4, 2             ; a message was open: it is cut
        push  r4
        push  r4
        ldi   r1, 0
parity: mov   r4, r0
        ldi   r7, 0
        ldi   r5, 8
ones:   shr   r4
        adc   r7, r1            ; r1 = 0: adds the carry
        djnz  r5, ones
        shr   r7
        bcs   next              ; an odd number of ones: not a call
        mov   r4, r0
        andi  r4, 0x7F
        cmpi  r4, 0x60          ; to all
        beq   open
        cmpi  r4, 0x20          ; feedback to all
        beq   open
        xor   r4, r3            ; for ga this leaves kk alone
        beq   ack
        cmpi  r4, 0x40
        beq   inq
        cmpi  r4, 0x60
        bne   next              ; reserved, or another address
open:   ldi   r4, 1
        push  r4
        push  r0
        ldi   r1, HDR
        bra   next

; ---- a window: send ----
ack:    ldi   r0, 0x20          ; 20, and its X-Or byte 20
        bra   reply
inq:    bfe   next              ; no request: stay silent
        pop   r0                ; the header of the oldest one
reply:  mov   r2, r0
        mov   r1, r0
        andi  r1, 15
        addi  r1, 1             ; characters after this one
        waitd 5                 ; timing: tick 24 of the call; a PUSH before it waits only while the outbox is full
        set   DE
        waitd 1                 ; tick 25
send:   sett  r6                ; a new grid from each start bit
        clr   TXD
        ldih  r0, 0x02          ; ninth bit 0, stop bit 1
        ldi   r5, 10
txbit:  shr   r0
        waitd 2
        wrc   TXD
        djnz  r5, txbit
        waitd 2                 ; the end of the stop bit
        cmpi  r1, 0
        beq   done
        addi  r1, -1
        beq   last
        pop   r0
        xor   r2, r0
        bra   send
last:   mov   r0, r2            ; the X-Or byte
        bra   send
done:   clr   DE                ; r1 = 0: no message open
        bra   next
