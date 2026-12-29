; sdi12.s: the bus side of an SDI-12 sensor (Version 1.4), on thread 0 alone.
;
; What it does. A data recorder wakes the sensor with a break and sends a
; command, address ... '!', at 1200 baud 7E1. This firmware finds the break,
; checks address, parity, stop bits and pauses, hands every good character of
; a command to the host, takes the text of the answer from the host and sends
; it: line direction, marking, parity, CRC, CR LF, service request, abort.
;
; Pins (1 = marking = idle, 0 = spacing; the transceiver outside inverts):
;   ui3 (11) RXD   level of the bus, our own characters included
;   uo5 (21) TXD   level we put on the bus while DE = 1
;   uo6 (22) DE    1 = our transmitter is on
;
; Host interface (thread 0; thread 1 is not used):
;   inbox   first the sensor's address, one byte. Then, for every complete
;           command except a!, ?! and aAb!, one record: the body (0 to 75
;           printable characters) and an end byte:
;             0x0D  send address, body, CR LF
;             0x03  send address, body, CRC, CR LF
;             0x05  as 0x0D, then a measurement runs: 0x06 in the inbox sends
;                   the service request (address CR LF), a break aborts it
;             0x15  alone: do not answer
;   outbox  each good character of a command to us, '!' last; 0x15 when a
;           command is broken off; 0x18 when a break aborts a measurement.
;
; Time. The timer ticks 4 times a bit (T = 1/4800 s) and is restarted at each
; start edge, at the end of a break and when DE rises.
;   break: low for 40 to 46 T, 8.3 to 9.6 ms      (KR38.4, .5: 6.1 to 12.0)
;   marking after a break: 39 T, 8.13 ms, counted anew (38 to 39 T) from
;   whatever comes too early                      (KR38.6: 7.9 to 8.33)
;   pause inside a command: 39 T after its last character  (KR38.10, .28)
;   standby: 449 T, 93.5 ms of marking (90.0 after an answer) (KR38.11, .12)
;   DE to the first start bit: 48 T, 10.0 ms; DE rises as soon as the stop bit
;   of '!' is checked and the record's first byte is there, so the answer
;   starts 9.6 to 12.6 ms after the end of '!'    (KR38.8: 7.93 to 15.40)
;   DE falls 2 T, 0.42 ms after the end of LF     (KR38.9: 0 to 7.90)
;   characters follow each other without a gap    (KR38.10, .13, .14)
;
; Limits. CLK_HZ from 960 kHz to 300 MHz (.assert below). The host must supply
; the first byte of a record within 3 ms of '!', each next one before the stop
; bit of the character before it ends, and must keep emptying the outbox.
; Nothing is received while DE = 1.
;
; Facts of TASK.md used: KR38.1 .2 .3 .32 (line, characters), .4 .5 .6 .11 .12
; (break, marking, standby), .8 .9 .10 .13 .14 (timing of the answer), .15 .16
; .18 .19 (address, commands), .20 .21 .22 .23 .26 (CRC, examples), .24 .25
; (service request, abort), .27 .28 (retries, no answer), .33 (unverified: the
; recorder's bit rate is taken to be within 1%).

.equ CLK_HZ, 60000000
.equ RXD, ui3
.equ TXD, uo5
.equ DE,  uo6
.equ T, (CLK_HZ + 2400) / 4800          ; a quarter of a bit

.assert CLK_HZ >= 960000, "sdi12 needs at least 960 kHz"
.assert CLK_HZ <= 300000000, "a quarter of a bit does not fit the 16-bit timer period"

.equ CMD_CUT, 0x15
.equ ABORTED, 0x18

; r7 our address   r6 T   r5 what to tell the host if the line breaks us off
; (0 nothing, CMD_CUT inside a command, ABORTED while a measurement runs)
; r0 the character, r1-r3 work, r4 new address / CRC

        ldw   r6, T
        sett  r6
        pop   r7                        ; our address
                                        ; r5 = 0 after reset, set again for a restart
        ldi   r5, 0

; ---------------------------------------------------------------- standby
standby:
        wt0   RXD
        call  low                       ; comes back only if it was no break
        bra   standby

; The line is low. Return when it rises too soon for a break; a break goes to
; brk. low: it fell just now. lowl: it fell earlier, r1 steps of 4 T are left.
low:    ldi   r1, 11
lowl:   setd  4
        wt1t  RXD
        bcc   lowx
        djnz  r1, lowl
brk:    call  report                    ; a break: tell the host at once
        wt1   RXD
        bra   rose
lowx:   ret

; Tell the host about a command or a measurement that is broken off, once.
report: cmpi  r5, 0
        beq   lowx
        push  r5
        ldi   r5, 0
        ret

; ---------------------------------------------------------------- marking
rose:   sett  r6                        ; marking starts now
        setd  39
mark:   call  report                    ; deadline: 39 T after the marking began
        wt0t  RXD
        bcc   early

; ---------------------------------------------------------------- address
look:   setd  205                       ; 39 + 205 + 205 T without a start bit
        wt0t  RXD
        bcc   first
        setd  205
        wt0t  RXD
        bcs   standby
first:  call  rx                        ; r5 = 0: not yet told to the host
        cmp   r0, r7
        beq   mine
        cmpi  r0, '?'
        bne   standby

; ---------------------------------------------------------------- a command
mine:   ldi   r5, CMD_CUT
        push  r0
        call  rxc
        cmpi  r0, '!'
        beq   self                      ; a! or ?!
        cmpi  r0, 'A'
        bne   isend
        call  rxc                       ; aAb!
        mov   r4, r0
        call  rxc
        mov   r7, r4                    ; from now on b is the address
self:   ldi   r5, 0x0D                  ; the empty record
        bra   answer

more:   call  rxc
isend:  cmpi  r0, '!'
        bne   more
        setd  41                        ; 39 T after the end of '!'
        pop   r5                        ; the record's first byte
        cmpi  r5, 0x15
        bne   answer
        ldi   r5, 0                     ; no answer, and nothing to tell
        bra   mark

; ---------------------------------------------------------------- too early
; The line falls before the marking was long enough. What comes is not looked
; at, only timed: the marking starts again at the last rise, or, if that is the
; rise into a stop bit (36 T after the first fall), at the end of the character.
early:  sett  r6
        setd  38                        ; the middle of a stop bit
fell:   rdt   r2                        ; the last fall, -38 to 0
        wt1t  RXD
        bcs   still
        rdt   r1                        ; the last rise, -38 to 0
        wt0t  RXD
        bcc   fell
        addi  r1, 39                    ; ticks left until 39 T after the rise
        cmpi  r1, 35
        bcs   wait
        ldi   r1, 41                    ; ... after the end of the character
wait:   setd  1
        wt0t  RXD
        bcc   early
        djnz  r1, wait
        bra   look
still:  addi  r2, 44                    ; low for -r2 T, 41 to 44 T are a break
        shr   r2
        shr   r2
        mov   r1, r2
        bra   lowrise

; ---------------------------------------------------------------- receive
; rxc: the next character of a command, from 38 T of the one before.
; rx: a character whose start bit has just begun. Returns 38 T after the start
; edge with r0 = the character, told to the host if r5 is not 0. A wrong
; character does not return.
rxc:    setd  41
        wt0t  RXD
        bcs   mark                      ; a pause: 39 T of marking are over
rx:     sett  r6
        ldi   r1, 8
        ldi   r2, 0
        waitd 2                         ; the middle of the start bit
        bp1   RXD, torose               ; no start bit
rxbit:  waitd 4
        inr   r3, RXD
        xor   r2, r3                    ; parity
        shr   r3
        rcr   r0
        djnz  r1, rxbit
        waitd 4                         ; the middle of the stop bit
        bp0   RXD, badstop
        shr   r2
        bcs   badpar
        swap  r0
        andi  r0, 0x7F
        cmpi  r5, 0
        beq   rxx
        push  r0
rxx:    ret

badpar: setd  41                        ; 39 T after its end
        bra   mark

; Stop bit 0: perhaps a break that began inside the character. The z samples
; before it that were 0 too say how long the line has been low: 4z to 4z+4 T.
badstop:
        ori   r0, 0xFF                  ; ends the loop after z = 8
        ldi   r1, 11
zeros:  dec   r1
        shl   r0
        bcc   zeros                     ; bound 9
lowrise:
        call  lowl                      ; r1 = 10 - z
torose: bra   rose

; ---------------------------------------------------------------- answer
; r5 = the first byte of the record.
answer: sett  r6
        set   TXD
        set   DE
        waitd 44                        ; tx waits 4 more
        ldi   r4, 0                     ; CRC
        mov   r0, r7
        call  txcrc
        mov   r0, r5
body:   cmpi  r0, 0x20
        bcs   bodyx
        call  txcrc
        pop   r0
        bra   body
bodyx:  mov   r5, r0                    ; the end byte
        cmpi  r5, 0x03
        bne   crlf
        ldi   r0, 4                     ; 0x40 once 4 bits are shifted in
        ldi   r1, 4
crcbit: shl   r4
        rcl   r0
        djnz  r1, crcbit
        call  tx
        ldi   r0, 1                     ; 0x40 once 6 bits are shifted in
        ldi   r1, 6
        djnz  r5, crcbit                ; three characters, r5 = 3 to 0
crlf:   ldi   r0, 0x0D
        call  tx
        ldi   r0, 0x0A
        call  tx
        waitd 6                         ; the stop bit and 2 T
        clr   DE
        cmpi  r5, 0x05
        beq   measure
        ldi   r5, 0
        setd  20                        ; 432 T to standby from the end of LF
        bra   mark

; ---------------------------------------------------------------- measurement
measure:
        ldi   r5, ABORTED               ; what a break tells the host
meas:   bfne  ready
        bp1   RXD, meas
        call  low
        bra   meas
ready:  pop   r5                        ; 0x06
        bra   self                      ; the service request: address CR LF

; ---------------------------------------------------------------- transmit
; tx: send r0 (7 bits) with parity; txcrc: and take it into the CRC in r4.
; Called in the stop bit of the character before; returns in its own.
txcrc:  xor   r4, r0
        ldw   r1, 0xA001
        ldi   r3, 8
crc1:   shr   r4
        bcc   crc0
        xor   r4, r1
crc0:   djnz  r3, crc1
tx:     mov   r1, r0
        ldi   r2, 0
        ldi   r3, 7
        waitd 4                         ; timing: the host supplies the body faster than it is sent (TASK 4)
        clr   TXD                       ; start bit
txbit:  waitd 4
        outr  TXD, r1
        xor   r2, r1                    ; bit 0: parity so far
        shr   r1
        djnz  r3, txbit
        waitd 4
        outr  TXD, r2
        waitd 4
        set   TXD                       ; stop bit
        ret
