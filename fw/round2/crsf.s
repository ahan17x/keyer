; crsf.s - a flight controller (address 0xC8) on the CRSF serial link
;
; Full duplex UART, 416666 baud, 8N1, not inverted. Thread 0 sends, thread 1
; receives; both run at the same time and never wait for the other direction.
;   Receive: every frame with a good sync byte and LEN 2..62 gives a record
;     LEN, type, payload, status (01 CRC right, 00 wrong or cut short).
;     A bad sync byte or LEN: the line is ignored until it has been idle.
;   Answer (right CRC only): ping 28, parameter read 2C, parameter write 2D.
;   Send for the host: LEN, type, payload from the inbox; sync and CRC added.
;     A waiting reply goes before the next host frame.
;
; Pins  RX ui3 (pin 11), TX uo5 (pin 21). Between the threads, leave
;       unconnected: uio0-7 (a byte of the request: first the origin, then the
;       parameter number or the written value), uo2 and uo3 (bits 0 and 2 of
;       the request's type), uo4 (REQ: thread 1 sets, thread 0 clears), uo6
;       (ACK: thread 0 has read the origin; thread 1 clears it when the second
;       byte is on uio).
; Host  loads the program and, after a reset, starts thread 0 only (it starts
;       thread 1).
;       Inbox 0: frames to send, LEN type payload (LEN bytes, LEN 2..62).
;       Outbox 1: the records.
; Limits  CLK_HZ 60 or 50 MHz (any clock where a bit is a whole number of
;       clocks within 60 ns over a character, 40 MHz up). One request at a
;       time: the next one may come when the reply to the last was heard. The
;       host must keep the outbox from staying full: a blocked PUSH stops the
;       receiver. A pause of 19 bit times (45 us) or more ends a frame.
; Facts KR28.1 .2 (line), .4 .5 .6 .9 .10 (frame, sync bytes, CRC), .8 (extra
;       bytes), .11 .12 .16 .18 .20 .22 .30 (requests, replies), .25-.28 (8N1).
;
; CRC-8 poly 0xD5, most significant bit first, is kept bit-reversed: data in
; through REV8, eight steps SHR / XORI 0xAB, one per bit time on the line.

.equ CLK_HZ, 60000000
.equ BAUD, 416666
.equ BIT, (CLK_HZ + BAUD / 2) / BAUD      ; clocks per bit: 144 at 60 MHz, 120 at 50 MHz
.assert BIT >= 96, "CLK_HZ too low: under 48 slots per bit"
.assert BIT <= 255, "CLK_HZ too high: the bit period must fit LDI"
.assert 9 * BIT * 1000000000 / CLK_HZ >= 21540, "bit period off by more than 60 ns a character"
.assert 9 * BIT * 1000000000 / CLK_HZ <= 21660, "bit period off by more than 60 ns a character"

.equ RX, ui3
.equ TX, uo5
.equ K0, uo2            ; bit 0 of the request's type (1: write)
.equ K2, uo3            ; bit 2 of the request's type (0: ping)
.equ REQ, uo4
.equ ACK, uo6
.equ POLY, 0xAB         ; 0xD5 reversed
.equ SYNC, 0xC8
.equ GAP, 20            ; bit times of idle line that end a frame (10 are allowed inside)

; ---- both threads start at 0, all registers 0; TX is 0 until thread 0 has been here
        ldi   r2, BIT
        sett  r2
        bp0   TX, txinit
        jmp   hunt              ; thread 1

; ==== thread 0: transmitter ====
; r0 data, then r3 (32 bits, sent from r0 bit 0); r1 CRC; r2 scratch; r4 bits;
; r5 bytes; r6 origin, or a host frame's byte count; r7 the parameter's value
txinit: set   TX
        start
        ldi   r0, 0xFF
        outoe r0
        waitd 20                ; TX high for 48 us before the first start bit

idle:   setd  1                 ; the next start bit: 1 to 2 bit times from here
        bp1   REQ, reply
        bfe   idle

; ---- a host frame
        ldi   r0, SYNC
        call  tx1
        pop   r0                ; LEN
        mov   r6, r0
        call  tx1
        ldi   r1, 0
        bra   hnext
hbyte:  pop   r0
        call  tx1
hnext:  djnz  r6, hbyte
        bra   tail

; ---- the last two bytes of a reply, then the CRC
tail2:  call  tx2
tail:   mov   r0, r1
        rev8  r0
        call  tx1
        bra   idle

; ---- a reply
reply:  inb   r6                ; origin
        clr   REQ
        set   ACK
        wt0   ACK               ; the second byte is on uio from here to the next request
        ldi   r0, SYNC
        call  tx1
        bp1   K2, param

        ldw   r0, 0x2918        ; ping: device info
        call  head
        ldw   r0, 0x654B        ; "Keye"
        ldw   r3, 0x6579
        call  tx4
        ldi   r0, 0x72          ; "r" 00, 00 01
        ldih  r3, 0x01
        call  tx4
        ldw   r0, 0x40E2        ; E2 40, 00 00
        call  tx4
        ldw   r0, 0x1405        ; 05 14, 00 02
        ldih  r3, 0x02
        call  tx4
        ldw   r0, 0x0301        ; 01 03, 01 parameter, version 00
        ldi   r3, 0x01
        call  tx2
        bra   tail2

param:  bp0   K0, read
        ldw   r0, 0x2D06        ; write
        call  head
        inb   r7                ; the new value
        mov   r0, r7
        swap  r0
        ori   r0, 0x01
        bra   tail2

read:   inb   r2                ; parameter number
        ldi   r0, 0x0F
        cmpi  r2, 1
        bcs   rdlen
        ldi   r0, 0x1A
        beq   rdlen
        ldi   r0, 0x08
rdlen:  ldih  r0, 0x2B
        call  head
        inb   r0
        call  tx2               ; parameter, no chunks remaining
        inb   r2
        cmpi  r2, 1
        beq   mode
        bcs   root
        ldih  r0, 0x7F          ; 00 7F: out of range
        bra   tail2

root:   ldih  r0, 0x0B          ; 00 0B
        call  tx2
        ldw   r0, 0x4F52        ; "ROOT"
        ldw   r3, 0x544F
        call  tx4
        ldih  r0, 0x01          ; 00 01
        call  tx2
        ldi   r0, 0xFF
        call  tx1
        bra   tail

mode:   ldih  r0, 0x09          ; 00 09
        call  tx2
        ldw   r0, 0x6F4D        ; "Mode"
        ldw   r3, 0x6564
        call  tx4
        ldih  r0, 0x30          ; 00 "0;1"
        ldw   r3, 0x313B
        call  tx4
        ldw   r0, 0x323B        ; ";2;3"
        ldw   r3, 0x333B
        call  tx4
        mov   r0, r7            ; 00 vv, 00 03
        swap  r0
        ldih  r3, 0x03
        call  tx4
        bra   tail2             ; 00 00

; ---- send r0[7:0] (tx1), r0 low byte first (tx2: then r0 = r3, r3 = 0), LEN and
; type in r0 with the origin and C8 (head), r0 then r3 (tx4: then both are 0)
tx1:    ldi   r5, 1
        bra   txbyte
tx2:    ldi   r5, 2
        bra   txbyte
head:   mov   r1, r0            ; makes the CRC 0 after LEN
        rev8  r1
        mov   r3, r6
        ldih  r3, 0xC8
tx4:    ldi   r5, 4
txbyte: mov   r2, r0
        rev8  r2
        xor   r1, r2
        andi  r1, 0xFF
        ldi   r2, BIT
        ldi   r4, 8
        waitd 1                 ; timing: the end of the last stop bit; the line idles high while an inbox byte or ACK is awaited
        sett  r2
        clr   TX                ; start bit
txbit:  shr   r1
        bcc   txdata
        xori  r1, POLY
txdata: shr   r3
        rcr   r0
        waitd 1
        wrc   TX
        djnz  r4, txbit
        waitd 1
        set   TX                ; stop bit
        dec   r5
        bne   txbyte
        ret

; ==== thread 1: receiver ====
; r0 byte; r1 CRC; r2 BIT; r3 type (0: no request); r4 saved LR; r5 origin and second
; byte of this frame; r6 second byte for thread 0; r7 record bytes still to come (0: no
; record open)

; ---- the line went idle: complete a record that is open
cut:    cmpi  r7, 0
        beq   hunt
        ldi   r0, 0
fill:   push  r0
        djnz  r7, fill
        bra   hunt

; ---- the CRC byte is in: status, then hand a request to thread 0
last:   cmpi  r1, 1             ; C = 1: the CRC is right
        ldi   r0, 0
        rcl   r0
        push  r0
        beq   next
        mov   r3, r3
        beq   next
        outb  r5
        swap  r5
        mov   r6, r5
        outr  K0, r3
        shr   r3
        shr   r3
        outr  K2, r3
        set   REQ

next:   wt1   RX                ; the stop bit
hunt:   call  getidl            ; sync byte (r7 = 0)
        cmpi  r0, 0xC6
        beq   bad
        mov   r3, r0
        andi  r3, 0xF1
        cmpi  r3, 0xC0
        beq   synced            ; C0 C2 C4 C8 CC CE (CA is never sent)
        mov   r3, r0
        andi  r3, 0xF8
        cmpi  r3, 0x90
        beq   synced            ; 90-97
        mov   r3, r0
        andi  r3, 0x6F
        beq   synced            ; 00 10 80
        cmpi  r0, 0x0E
        beq   synced
        addi  r0, -0x12
        cmpi  r0, 3
        bcs   synced            ; 12-14
        xori  r0, 0xD8
        cmpi  r0, 5
        bcs   synced            ; EA-EE
bad:    call  getb              ; ignore the line until GETB times out
        bra   bad

synced: call  getb              ; LEN
        mov   r3, r0
        addi  r3, -2
        cmpi  r3, 61
        bcc   bad
        push  r0
        mov   r7, r0
        ldi   r1, 0
        call  field             ; type
        mov   r3, r0
        andi  r0, 0xFB
        cmpi  r0, 0x28
        beq   dest              ; 28 2C
        cmpi  r3, 0x2D
        bne   noreq
dest:   call  field             ; destination: C8, or 00 (a ping; not sent in others)
        cmpi  r0, 0
        beq   mine
        cmpi  r0, 0xC8
        bne   noreq
mine:   call  field             ; origin
        mov   r5, r0
        cmpi  r3, 0x2D
        bne   second
        call  field             ; a write: the parameter number, always 1
second: call  field             ; parameter number, or the value written
        swap  r0
        or    r5, r0
        bra   rest
noreq:  ldi   r3, 0
rest:   call  field
        bra   rest

; ---- the next byte of the record in r0, pushed; the CRC byte goes to LAST
field:  rdlr  r4
        call  getb
        rev8  r0
        xor   r1, r0
        rev8  r0
        dec   r7
        beq   last
        push  r0
        jmpr  r4

; ---- one character in r0; to CUT when the line stays idle for GAP bit times
getb:   wt1   RX                ; the stop bit of the last one
getidl: bp0   ACK, noack
        outb  r6
        clr   ACK
noack:  setd  GAP
        wt0t  RX                ; start bit
        bcs   cut
        delay BIT / 4 - 6       ; to the middle of it
        sett  r2
        ldi   r0, 0x80          ; the 1 falls out after eight bits
rxbit:  shr   r1                ; one step of the CRC of the byte before
        bcc   rxsamp
        xori  r1, POLY
rxsamp: waitd 1
        rdc   RX
        rcr   r0
        bcc   rxbit
        swap  r0
        ret
