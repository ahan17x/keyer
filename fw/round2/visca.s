; visca.s: Keyer as one camera (peripheral device) on Sony's VISCA line.
;
; RS-232C at logic levels, 9600 bit/s, 8N1, least significant bit first
; (KR16.1, KR16.2), in the one-direction ring of KR16.9: packets for others go
; from RXD to TXD unchanged, packets for this camera are answered on TXD.
;
; Pins   RXD ui3 in, TXD uo5 out, DONE1 ui4 and DONE2 ui5 in (command in
;        socket 1 / 2 executed). Between the threads: uio0..7 carry a byte,
;        uo2 REQ, uo3 OWN, uo4 IDLE, uo6 MID, uo7 PEND are flags.
; Start  the host starts thread 0 at 0; it starts thread 1.
; Host   outbox of thread 0, per packet for this camera and per broadcast: its
;        message bytes (at most 14, all below 80), then one verdict byte:
;          A0+w address set to w, A8 IF_Clear, C1/C2 command taken in socket
;          1/2, D0 inquiry, E2 syntax error, E3 buffer full, E4 cancelled,
;          E5 no socket.
;        inbox of thread 0, per inquiry (D0): n (0..13), then n bytes 00..7F;
;        n = 0 answers "not executable" (z0 60 41 FF).
;
; Thread 0 receives (sample points 1.3 to 1.6 bits after the start edge, then
; every bit, good for a sender 2 % off), sorts the packets by their header and
; answers. A passing byte goes to thread 1 as soon as it is in
; (the header: once its stop bit has begun). Packets of
; this camera's own (answers, completions, broadcasts sent on) are given to
; thread 1 as a one-byte code, only when everything before them has left TXD
; and no passing packet is half received: passing packets go first.
; A packet for us is judged with the DONE levels sampled before its last byte,
; so a DONE before its end counts and one after it does not (KR16.29).
; Thread 1 sends from an 8-byte queue in r0..r3, which holds what arrives
; while an own packet (at most 5 bytes) is on TXD. Its characters are 9.905 to
; 9.925 bits long (start bit 0.95, stop bit 0.95, all edges within 0.08 bit),
; so the queue grows slowly behind a sender that is 2 % fast.
;
; Limits: one answer pending at a time (the controller waits for it); the host
;        must drain the outbox and give an inquiry's bytes, reception stops
;        while either blocks; more than about 400 passing bytes without any
;        pause at +2 % would fill the queue.
; Facts: KR16.1 2 4 5 6 7 9 11 13 14 15 16 18 19 20 21 23 29 31 34 35 36.

.equ CLK_HZ, 60000000

.equ RXD,   ui3
.equ DONE1, ui4
.equ DONE2, ui5
.equ TXD,   uo5
.equ REQ,   uo2             ; a byte for the queue is on uio; thread 1 clears it
.equ OWN,   uo3             ; the code of an own packet is on uio; thread 1 clears it
.equ IDLE,  uo4             ; thread 1: queue empty, last stop bit over
.equ MID,   uo6             ; thread 0: a passing packet is half received
.equ PEND,  uo7             ; thread 0: a packet for us is in, not yet answered

.equ RXTICK, (CLK_HZ + 48000) / 96000      ; receiver tick, 1/10 bit
.equ TXTICK, (CLK_HZ + 240000) / 480000    ; transmitter tick, 1/50 bit
.equ TXDLY,  3 * TXTICK / 2 - 1            ; start edge 3 ticks into its bit
.equ TXSTOP, (CLK_HZ * 9905 / 9600000 - 12 + TXTICK - 1) / TXTICK - 450  ; whole character 9.905 to 9.925 bits
.assert TXTICK >= 5, "visca.s: CLK_HZ too low (at least 2.4 MHz)"
.assert TXDLY <= 255, "visca.s: CLK_HZ too high (at most 80 MHz)"

; ---------------------------------------------------------------- thread 0
        bp1   TXD, tx               ; thread 1 starts here too, TXD is 1 then
        set   TXD
        start
        ldi   r1, 0xFF
        outoe r1
        sett  r1                    ; lets the first waitd of getb pass
        ldi   r3, 0x81              ; r3 = our header, 80 + address
        wt1   RXD

; r2 = bytes in the message, r4 = its first two, r5 = DONE levels,
; r6 = busy sockets, r7 = DONE levels already dealt with (bit y-1 = socket y)
main:   call  getb
        cmp   r0, r3
        beq   mine
        cmpi  r0, 0x88
        beq   mine
        set   MID                   ; for someone else: send it on,
        waitd 11                    ; from the stop bit of its header
        call  putb
        call  wait
relay:  call  putb
        cmpi  r0, 0xFF
        beq   passed
        call  getb
        bra   relay
passed: clr   MID
        bra   main

; Thread 1 starts: TXD stays 1, then the power-on message
tx:     ldi   r6, TXTICK
        sett  r6
        waitd 255                   ; 10.2 bit times of 1
        waitd 255
        ldi   r7, 0x90
        ldi   r5, 0x38              ; power-on message
        jmp   short

; A packet for us or a broadcast
mine:   ldi   r2, 0
mine0:  ldi   r4, 0                 ; no or bad message: r4 = 0
next:   call  getb
        cmpi  r0, 0xFF
        beq   mend
        cmpi  r0, 0x80
        bcc   bad
        inc   r2
        cmpi  r2, 15
        bcc   bad
        push  r0
        cmpi  r2, 3
        bcc   next
        swap  r4                    ; one byte: r4 = first; more: first, second
        or    r4, r0
        bra   next
bad:    ldi   r2, 0x80
        bra   mine0
mend:   set   PEND
        ldw   r1, 0xD080            ; 30 0w: our header is 8w from now on
        add   r1, r4
        cmpi  r1, 0x88
        bcc   main
        mov   r3, r1
        bra   main

putb:   wt0   REQ                   ; r0 to thread 1's queue
        outb  r0
        set   REQ
        ret

; r0 = the next byte on RXD. Returns in its last data bit. While it waits for
; the start bit it hands own packets to thread 1.
getb:   waitd 11                    ; timing: REQ is clear and the outbox has room
wait:   bp1   PEND, frozen
        inr   r5, DONE2
        rdc   DONE1
        rcl   r5
frozen: and   r7, r5
        bp0   RXD, startb
        bp1   MID, wait
        bp1   OWN, wait
        bp0   IDLE, wait
        mov   r1, r5
        xor   r1, r7
        and   r1, r6                ; DONE rose with a command in the socket
        bne   rose
        bp0   PEND, wait
        bra   judge
rose:   cmpi  r1, 3
        bne   one
        ldi   r1, 1
one:    xor   r6, r1
        or    r7, r1
        ori   r1, 0x50              ; completion
own:    outb  r1
        set   OWN
        bp1   RXD, wait
startb: ldw   r1, RXTICK
        sett  r1
        waitd 13
        ldi   r0, 0x80
rbit:   rdc   RXD
        rcr   r0
        bcs   rdone
        waitd 10
        bra   rbit
rdone:  swap  r0
        ret

; Judge the packet in r4
judge:  clr   PEND
        mov   r1, r4
        swap  r1
        andi  r1, 0xFF
        beq   single
        cmpi  r1, 0x30
        beq   addr
        cmpi  r1, 0x09
        beq   inq
        cmpi  r1, 0x01
        bne   syntax
        andi  r4, 0xFF
        beq   ifclr
        ldi   r1, 0xE3              ; command
        cmpi  r6, 3
        beq   answer
        mov   r1, r6
        andi  r1, 1
        inc   r1                    ; lowest free socket
        or    r6, r1
        ori   r1, 0xC0
        bra   answer
ifclr:  ldi   r6, 0
        ldi   r1, 0xA8
        bra   answer
addr:   mov   r1, r3
        xori  r1, 0x20
        bra   answer
single: addi  r4, -0x20             ; one byte: a cancel, or wrong
        cmpi  r4, 16
        bcc   syntax
        ldi   r1, 0xE5
        cmpi  r4, 3
        bcc   answer
        and   r4, r6
        beq   answer
        xor   r6, r4
        ldi   r1, 0xE4
        bra   answer
syntax: ldi   r1, 0xE2
answer: push  r1                    ; the verdict; its code for thread 1 is
        xori  r1, 0x80              ; 41 42 62..65 21..27 28
        bra   own

inq:    ldi   r1, 0xD0
        push  r1
        pop   r2
        mov   r0, r3
        shl   r0
        shl   r0
        shl   r0
        shl   r0
        ori   r0, 0x80              ; outb takes the low byte, z0
        call  putb
        cmpi  r2, 0
        beq   noexec
        ldi   r0, 0x50
info:   call  putb
        pop   r0
        djnz  r2, info              ; bound 13
last:   call  putb
        ldi   r0, 0xFF
        call  putb
        setd  0
        jmp   main
noexec: ldi   r0, 0x60
        call  putb
        ldi   r0, 0x41
        bra   last

; ---------------------------------------------------------------- thread 1
; r0..r3 = queue, next byte in r0[7:0], empty places 0; r4 = bytes in it + 2;
; r7 = z0
own1:   clr   IDLE                  ; the queue is empty: fill in an own packet
        inb   r5
        clr   OWN
        cmpi  r5, 0x60
        bcc   err
        cmpi  r5, 0x40
        bcc   short
        cmpi  r5, 0x28
        beq   ifc
        mov   r7, r5                ; 2w: 88 30 0(w+1) FF
        shl   r7
        shl   r7
        shl   r7
        shl   r7
        andi  r7, 0xF0
        ori   r7, 0x80
        mov   r1, r5
        addi  r1, -0x1F
        ldih  r1, 0xFF
        ldw   r0, 0x3088
        ldi   r4, 4 + 2
        bra   send
ifc:    ldw   r0, 0x0188            ; 88 01 00 01 FF
        ldih  r1, 0x01
        ldi   r2, 0xFF
        ldi   r4, 5 + 2
        bra   send
err:    mov   r1, r5                ; 6e: z0 60 0e FF
        andi  r1, 0x0F
        ldih  r1, 0xFF
        andi  r5, 0xF0
        ldi   r4, 4 + 2
        bra   head
short:  ldi   r1, 0xFF              ; c: z0 c FF
        ldi   r4, 3 + 2
head:   swap  r5
        mov   r0, r5
        or    r0, r7

send:   clr   IDLE
        ldi   r6, TXTICK
        sett  r6
        delay TXDLY
        clr   TXD
        call  poll
        ldi   r6, 8
tbit:   shr   r3
        rcr   r2
        rcr   r1
        rcr   r0
        waitd 50
        wrc   TXD
        djnz  r6, tbit
        dec   r4
        waitd 50
        set   TXD
        call  poll
        waitd TXSTOP
more:   cmpi  r4, 2
        bne   send
        bp0   OWN, noown
        bra   own1
noown:  bp1   REQ, noidle
        set   IDLE
noidle: call  poll
        bra   more

; Take the byte on uio into the queue, if there is one and room for it. Only
; between two characters' data bits, when the queue is aligned.
poll:   bp0   REQ, pret
        cmpi  r4, 8 + 2
        bcc   pret
        inb   r5
        clr   REQ
        mov   r6, r4
        inc   r4
        shr   r6                    ; register 1..4, C = its high byte
        bcc   even
        swap  r5
even:   djnz  r6, p1
        or    r0, r5
        ret
p1:     djnz  r6, p2
        or    r1, r5
        ret
p2:     djnz  r6, p3
        or    r2, r5
        ret
p3:     or    r3, r5
pret:   ret
