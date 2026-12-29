; directnet.s: Keyer as a Koyo DirectNET slave station (R2-33), HEX mode.
;
; What it does. Waits for the enquiry 4E, address + 20, 05 on ui3, answers
; 4E, address + 20, 06 after a silence, takes the 17-character header, answers
; ACK or NAK, then takes the blocks of a write or sends the blocks of a read
; until the master's EOT. Gives up with one EOT when no header comes, or when
; a header stops.
;
; Pins.   ui3 (pin 11) in: the master's line. uo5 (pin 21) out: Keyer's line.
;         Logic levels, idle high (KR33.31).
; Line.   19200 bit/s, start 0, 8 data bits LSB first, odd parity, stop 1
;         (KR33.1 to KR33.4). Keyer leaves 0.5 to 1 bit idle after a character.
; Host.   Thread 0 only; thread 1 is not used. Inbox: the station address
;         (01 to 5A), then only the data bytes of the blocks Keyer sends.
;         Outbox:
;           01, bytes 2 to 15, then 06 or 15    a header and the answer to it
;           02, the data, then 06 or 15         a block written, and the answer
;           11 / 12                             data wanted: next / same block
;           04                                  the master's EOT
;           18                                  time-out, Keyer gives up
; Times.  A half bit is one timer tick. Enquiry answer: 60.5 to 61 bit times
;         after the start edge of the 05 (50 bit times of silence; a character
;         before that cancels it). Other answers:
;         11 to 11.5 bit times after the start edge of the last character.
;         Time-out: 255 x 50 bit times = 664 ms without a character, counted
;         again from each character of the header (600 to 800 ms allowed).
; Limits. CLK_HZ from 4 MHz (208 cycles a bit) to 100 MHz. A request of 0
;         bytes and ASCII mode are not handled. A retried header has the same
;         time-out as the first; there is none in the data blocks. A character
;         that has no place where it comes is ignored.
; Facts.  KR33.1 to KR33.4, KR33.7 to KR33.20, KR33.22 to KR33.26, KR33.28,
;         KR33.31.
;
; Registers.  r0 character   r1, r2 scratch (getc, txc, blk)
;   r3 idle: last character; header: time-out count; blocks: end character
;   r4 low byte: exclusive OR of what getc returned; high byte 1: an error
;   r5 idle: character before r3; header: position 2 to 17, or FIRST;
;      blocks: bytes left in the block
;   r6 idle: character before r5; header: digits; blocks: bytes still to move,
;      complete blocks x 256 + bytes in the last block
;   r7 low byte: address + 20; high byte: 1 in a write request

.equ CLK_HZ, 60000000
.equ BAUD, 19200
.equ HALF, (CLK_HZ + BAUD) / (2 * BAUD)     ; cycles in half a bit
.assert CLK_HZ >= 4000000, "CLK_HZ below 4 MHz is not supported"
.assert CLK_HZ <= 100000000, "CLK_HZ above 100 MHz is not supported"

.equ RX, ui3
.equ TX, uo5
.equ SOH, 0x01
.equ STX, 0x02
.equ ETX, 0x03
.equ EOT, 0x04
.equ ENQ, 0x05
.equ ACK, 0x06
.equ NAK, 0x15
.equ ETB, 0x17
.equ SEQ, 0x4E                  ; 'N', first character of an enquiry
.equ EV_NEXT, 0x11
.equ EV_SAME, 0x12
.equ EV_TIME, 0x18
.equ QUIET, 100                 ; getc's time-out, half bits (50 bit times)
.equ GIVEUP, 255                ; ... that many of them: 664 ms
.equ FIRST, 18                  ; r5 while the SOH is awaited

        set   TX                ; idle high, before anything else
        pop   r7
        addi  r7, 0x20
        bra   idle

; ---- the request is over: the master's EOT (r0 = 04) ----
over:   push  r0
; ---- idle: the last three characters are r6, r5, r3 ----
idle:   ldih  r7, 0
        ldi   r3, 0             ; three new characters are needed
enq:    ldi   r4, 0
        call  getc
        bcs   quiet
        mov   r6, r5
        mov   r5, r3
        mov   r3, r4            ; a bad character is 1xx and matches nothing
        bra   enq
quiet:  cmpi  r3, ENQ           ; silence: did an enquiry of ours end it?
        bne   enq
        cmp   r5, r7
        bne   enq
        cmpi  r6, SEQ
        bne   enq
        ldi   r0, SEQ
        call  txc
        mov   r0, r7
        call  txc
        ldi   r0, ACK
        call  txc

; ---- header: r5 = position of the next character ----
hdr:    ldi   r4, 0
        ldi   r5, FIRST
hnext:  ldi   r3, GIVEUP
hget:   call  getc
        bcc   hgot
        djnz  r3, hget
        ldi   r0, EV_TIME       ; no header, or it stopped
        push  r0
        ldi   r0, EOT
        call  txc
        bra   idle

; At 4 MHz a digit has 42 slots from the middle of its stop bit to the next
; start edge (no gap, a master 1% fast): the digits are decided first.
hgot:   cmpi  r5, 14
        bcc   hrest
        push  r0                ; positions 2 to 13
        cmpi  r5, 4
        beq   hfunc
        addi  r0, -0x30         ; digit to number
        cmpi  r0, 10
        bcs   hd2
        addi  r0, -0x11
        cmpi  r0, 6
        bcs   hd1
        ldih  r0, 1             ; no digit: the target can not match
hd1:    addi  r0, 10
hd2:    shl   r6
        shl   r6
        shl   r6
        shl   r6
        add   r6, r0            ; after position 13: blocks, bytes in the last
        cmpi  r5, 3
        bne   hinc
        mov   r1, r6            ; the target is complete
        addi  r1, 0x20
        cmp   r1, r7
        beq   hinc
hbad:   ldih  r4, 1
hinc:   inc   r5
        bra   hnext

hfunc:  cmpi  r0, 0x30          ; position 4: read
        beq   hinc
        ldih  r7, 1
        cmpi  r0, 0x38          ; ... or write
        beq   hinc
        bra   hbad
hrest:  cmpi  r5, 17
        beq   hlrc
        bcc   hfirst
        cmpi  r5, 16
        beq   hetb
        push  r0                ; 14, 15: master, only reported
        bra   hinc
hetb:   cmpi  r0, ETB
        beq   hinc
        bra   hbad
hfirst: cmpi  r4, EOT           ; EOT comes after a NAK
        beq   over
        cmpi  r4, SOH
        bne   hdr
        push  r0
        ldi   r4, 0
        ldi   r5, 1
        ldi   r6, 0
        ldih  r7, 0
        bra   hinc
hlrc:   xori  r4, ETB           ; r4 = LRC sent ^ LRC found ^ byte 16
        call  ans
        tst   r4, r4
        bne   hdr
        cmpi  r7, 0xFF
        bcs   rnext

; ---- write: a block, or EOT ----
wwait:  ldi   r4, 0
        call  getc
        bcs   wwait
        cmpi  r4, EOT
        beq   over
        cmpi  r4, STX
        bne   wwait
        push  r0
        call  blk
        ldi   r4, 0
wdata:  call  getc
        bcs   wdata
        push  r0
        djnz  r5, wdata
wend:   call  getc
        bcs   wend
        cmp   r0, r3
        beq   wlrc
        ldih  r4, 1
wlrc:   call  getc
        bcs   wlrc
        xor   r4, r3            ; as at hlrc
        call  ans
        tst   r4, r4
        bne   wwait             ; refused: the same block again
        call  blk
        sub   r6, r5
        bra   wwait

; ---- read: send a block, wait for ACK, NAK or EOT ----
rack:   call  blk
        sub   r6, r5
rnext:  tst   r6, r6
        beq   rdone
        ldi   r0, EV_NEXT
rsend:  push  r0
        call  blk
        ldi   r0, STX
        call  txc
        ldi   r4, 0
rdata:  pop   r0
        xor   r4, r0
        call  txc
        djnz  r5, rdata
        mov   r0, r3
        call  txc
        mov   r0, r4
        call  txc
rwait:  ldi   r4, 0
        call  getc
        bcs   rwait
        cmpi  r4, ACK
        beq   rack
        cmpi  r4, NAK
        ldi   r0, EV_SAME
        beq   rsend
        cmpi  r4, EOT
        bne   rwait
        ldi   r0, EOT
        jmp   over
rdone:  ldi   r0, EOT           ; all sent; the master answers EOT
        call  txc
        bra   wwait

; ---- blk: r5 = size of the block that comes, r3 = its end character ----
blk:    ldi   r3, ETX
        mov   r5, r6
        ldw   r1, 256
        cmp   r1, r6
        bcc   blk1              ; 256 or less: the last one
        mov   r5, r1
        ldi   r3, ETB
blk1:   ret

; ---- getc: r0 = a character, C = 0; or C = 1 after QUIET half bits ----
; r4 ^= r0; r4[15:8] = 1 after wrong parity or a stop bit of 0.
; Returns 13 slots after the middle of a good stop bit.
getc:   setd  QUIET             ; (before the first character the timer is off)
        wt0t  RX
        bcs   gret
        ldw   r0, HALF
        sett  r0                ; ticks count from the start edge
        ldi   r1, 10
        ldi   r2, 0
        waitd 1
gbit:   waitd 2                 ; the middle of data 0-7, parity, stop
        rdc   RX
        rcr   r0
        xor   r2, r0            ; r2[15]: parity of the bits so far
        djnz  r1, gbit
        shl   r0                ; the stop bit
        bcc   gbad
        shl   r0                ; the parity bit goes
        shl   r2                ; odd parity and a stop bit: even
        bcc   gok
gbad:   ldih  r4, 1
        wt1   RX                ; a stop bit of 0 has to end
        clc
gok:    swap  r0
        andi  r0, 0xFF
        xor   r4, r0
gret:   ret

; ---- ans: Z = 1: ACK, Z = 0: NAK, to the host and on the line ----
ans:    ldi   r0, ACK
        beq   ans1
        ldi   r0, NAK
ans1:   push  r0
; ---- txc: send the character r0 ----
txc:    ldi   r1, 8
        ldi   r2, 1             ; odd parity
        setd  0
        waitd 1                 ; the next tick
        clr   TX
tbit:   waitd 2
        outr  TX, r0
        xor   r2, r0
        shr   r0
        djnz  r1, tbit
        waitd 2
        outr  TX, r2
        waitd 2
        set   TX
        waitd 3                 ; stop bit and half a bit idle
        ret
