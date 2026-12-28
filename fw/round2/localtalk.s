; localtalk.s: one node of a LocalTalk link (LLAP), sending and receiving.
;
; What it does. FM-0 at 230.4 kbit/s, SDLC frames. Thread 0 does everything (the
; line is half duplex); thread 1 is not used. It sends the packets the host puts
; in the inbox with the RTS/CTS dialog, answers RTS with CTS and ENQ with ACK, and
; gives the host every data packet sent to NODE_ID or to 0xFF.
;
; Pins   ui3 (11) RXD   the line, 1 while no driver is on
;        uo5 (21) TXD   the level driven; while TXEN is 0 it is a private flag of
;                       this program: 1 = our RTS is out and waits for its CTS
;        uo6 (22) TXEN  1 = the driver is on
;
; Host   Load, start thread 0 at address 0.
;   inbox 0   packets one after another: destination, type (0x01-0x7F), data field
;             (2 to 600 bytes; its first two bytes hold its length, high byte
;             first, in their low ten bits). Source and FCS are added here.
;   outbox 0  a received data packet with its FCS (7E as 7D 5E, 7D as 7D 5D), then
;             7E 01 good or 7E 00 bad; and one result per packet to send: 7E 10
;             sent, 7E 11 given up after 32 attempts. Never one inside another.
;
; Limits. The host must keep the inbox filled while a packet goes out (a byte takes
; 35 us) and must empty the outbox: a full outbox stops the receiver, and the frame
; it was in then ends as a bad one. The length field must be 2 or more. No choice
; of NODE_ID by ENQ, no history bytes, no limit on deferrals. The clock must be 40
; MHz or more; TICK and BIT are rounded to whole cycles (exact TICK at 60, 50, 40).
; A frame whose third byte is 0 gives no record; one of a 2-byte packet has the first
; FCS byte there, and ends as a bad record if that is 0x01-0x7F.
;
; TASK.md facts: KR23.2-.10 (code, frame, FCS), .12, .13 (types, length), .14-.19
; (gaps, pulse, attempts), .20, .21 (errors, answers), .22-.25, .27 (idle line = 1).
;
; Registers: r6 = the packet being sent, 0 = none: [7:0] destination, [10:8] f,
; [15:11] attempts made (mod 32). f = 1 to 5 stands for L = 0 (or 1), 2, 4, 8, 16,
; the range of the random slots. The attempt is counted when its RTS goes out.
; r7 = type of the frame to send; in the receiver see act. r0 is scratch.

.equ CLK_HZ, 60000000
.equ NODE_ID, 0x2A

.equ RXD,  ui3
.equ TXD,  uo5
.equ TXEN, uo6

.equ BIT,   (CLK_HZ + 115200) / 230400      ; cycles per bit cell
.equ MID,   (CLK_HZ + 460800) / 921600 - 4  ; DELAY from the cell edge to its middle
.equ TICK,  (CLK_HZ + 625000) / 1250000     ; 0.8 us: idle, slots and the receiver
.equ SLOT,  125                             ; 100 us in ticks
.equ REPLY, 255                             ; 204 us in ticks, waits for a CTS
.equ FCSOK, 0x4F85                          ; 0xF0B8 after 7 more bits 0111111 (closing flag)

.assert CLK_HZ >= 40000000, "localtalk.s needs a clock of 40 MHz or more"
.assert TICK <= 255, "TICK must fit LDI"
.assert NODE_ID >= 1, "NODE_ID is 1 to 254"
.assert NODE_ID <= 254, "NODE_ID is 1 to 254"

start:  ldi   r6, 0
        clr   TXEN
        clr   TXD
        ldi   r0, TICK
        sett  r0

; ---- step 1: 400 us without activity, then n slots of 100 us. The timer counts
; from the last edge (or from TXEN's fall, or from a missed CTS).
idle:   ldi   r1, 0
        bra   load
done:   ldi   r1, 1             ; there was activity: a waiting packet has L >= 2
load:   ldi   r5, 0
        mov   r0, r6
        bne   held
        bfe   wait
        pop   r6                ; a new packet: destination
        ldih  r6, 1             ; no attempts, L = 0
held:   mov   r0, r6
        swap  r0
        andi  r0, 0xFF
        cmpi  r0, 5             ; L = 16 and the count back at 0: 32 have failed
        beq   giveup
        cmpi  r0, 1
        bne   backed
        add   r0, r1
        swap  r1
        add   r6, r1
backed: rdcyc r5                ; random: the cycle counter with its four digits
        mov   r1, r5            ; folded into one, and the attempts, so that a node
        swap  r1                ; nobody answers does not fall into a short cycle
        xor   r5, r1
        add   r5, r0
        mov   r1, r5
        shr   r1
        shr   r1
        shr   r1
        shr   r1
        xor   r5, r1
        andi  r0, 7
        ldi   r1, 1             ; r1 = L (1 for L = 0)
        bra   pow1
pow:    shl   r1
pow1:   djnz  r0, pow
        dec   r1
        and   r5, r1
wait:   addi  r5, 4
slot:   setd  SLOT
        wt0t  RXD
        bcc   act1
        djnz  r5, slot
        mov   r0, r6
        bne   rts
poll:   bp0   RXD, act1         ; idle for 400 us: a packet may go at once
        bfe   poll
        pop   r6
        ldih  r6, 1

; ---- step 2: count the attempt (L doubles, 2 to 16), pulse, RTS
rts:    mov   r0, r6
        swap  r0
        andi  r0, 7
        cmpi  r0, 5
        ldw   r0, 0x0800
        beq   rts1
        ldih  r0, 0x09
rts1:   add   r6, r0
        ldw   r0, BIT
        set   TXEN              ; the pulse, TXD = 0
        sett  r0
        waitd 2
        clr   TXEN
        waitd 3
        ldi   r7, 0x84
        bra   txown

act1:   jmp   act

; ---- 32 attempts failed: take the rest of the packet out of the inbox
giveup: pop   r7                ; the type
        pop   r5
        andi  r5, 3
        swap  r5
        pop   r1
        or    r5, r1
        ldi   r1, 0x11
drop:   addi  r5, -1            ; r5 - 1 bytes are left, the second length byte counted
        cmpi  r5, 1
        beq   result
        pop   r0
        bra   drop

senddata:
        pop   r7                ; the type
txown:  mov   r5, r6
        andi  r5, 0xFF

; ---- send a frame: r5 = destination, r7 = type; a data field from the inbox
tx:     ldw   r0, BIT
        set   TXD
        set   TXEN              ; one bit time at a steady level, then the first cell
        sett  r0
        ldi   r2, 0xFF          ; no stuffing
        call  sflag
        call  sflag
        ldi   r2, 5
        ldw   r4, 0xFFFF
        mov   r1, r5
        call  byte
        ldi   r1, NODE_ID
        call  byte
        mov   r1, r7
        call  byte
        cmpi  r7, 0x80
        bcc   fcs
        pop   r1
        mov   r5, r1
        andi  r5, 3
        swap  r5
        call  byte
        pop   r1
        or    r5, r1
        dec   r5
dloop:  call  byte              ; r5 = bytes left, this one counted
        dec   r5
        beq   fcs
        pop   r1
        bra   dloop
fcs:    mov   r1, r4
        not   r1
        call  byte
        mov   r1, r4            ; the CRC has moved on over that byte: its new low
        xori  r1, 0x87          ; byte is the old high byte ^ 0x78
        call  byte
        ldi   r2, 0xFF
        call  sflag
        ldw   r1, 0xFFFF        ; the abort sequence: 15 ones
        call  bit
        waitd 1
        clr   TXEN
        clr   TXD
        ldi   r0, TICK
        sett  r0
        delay 4                 ; the line rises when our driver goes off
        cmpi  r7, 0x84
        beq   sent_rts
        cmpi  r7, 0x80
        bcc   done1             ; CTS and ACK
        ldi   r1, 0x10
result: call  rec
        ldi   r6, 0
idle1:  jmp   idle
done1:  jmp   done

; ---- step 3: after an RTS. To 0xFF: 204 us of quiet, then the data.
sent_rts:
        cmpi  r5, 0xFF
        beq   reply
        set   TXD               ; a CTS is wanted
reply:  setd  REPLY
        wt0t  RXD
        bcc   act
        tstp  TXD
        beq   senddata          ; to 0xFF
        clr   TXD               ; no CTS: the attempt failed
        bra   idle1

; ---- the line is quiet again. TXD = 1: our RTS waits for its CTS.
quiet:  ldi   r4, 0             ; a frame still open is a bad one
        call  fend
        bp0   TXD, ans
        mov   r0, r7
        beq   reply             ; only a pulse: wait on
        clr   TXD
        mov   r0, r6
        ldih  r0, 0x85
        cmp   r0, r7            ; a CTS from the node we asked?
        beq   senddata
ans:    mov   r5, r7            ; back to the source (the high byte is not sent)
        swap  r7
        andi  r7, 0xFF
        cmpi  r7, 0x84          ; RTS: CTS
        beq   ans1
        cmpi  r7, 0x81          ; ENQ: ACK
        bne   done1
ans1:   inc   r7
        bra   tx

; ---- send a flag, or one byte: r1 = byte, r2 = ones in a row before a stuffed 0
; (0xFF: none), r3 = ones so far, r4 = CRC. Changes r0, r1, r3, r4.
sflag:  ldi   r1, 0x7E
byte:   ldih  r1, 1             ; a marker above the eight bits
bit:    shr   r1
        bcc   bit0
        xori  r4, 1
        inc   r3
        bra   crc
bit0:   ldi   r3, 0
crc:    shr   r4
        bcc   cell
        ldw   r0, 0x8408
        xor   r4, r0
cell:   cmpi  r3, 1             ; C = 1: a 0, which also changes in mid-cell
        waitd 1                 ; timing: POP before it; the host keeps the inbox filled
        inr   r0, TXD
        xori  r0, 1
        outr  TXD, r0
        delay MID
        bcc   ncell
        xori  r0, 1
        outr  TXD, r0
ncell:  cmp   r3, r2
        bne   nbit
        ldi   r3, 0             ; five ones: a 0 that is not in the CRC
        bra   cell
nbit:   cmpi  r1, 1
        bne   bit
        ret

; ---- the line fell: receive until it is quiet, then act on what came.
; r1 = byte being shifted in (bits 15:8, a marker below), r3 = the last samples,
; r4 = CRC, r5 = bytes since the flag (bit 15: a frame to ignore), r2 = source,
; type << 8 (bit 15: nothing goes to the outbox), r7 = destination; at the end r7 =
; r2 of a good control frame for this node, else below 0x100; 0 = no flag, a pulse.
act:    ldi   r0, TICK
        sett  r0
        ldi   r3, 0xFF
        ldi   r7, 0
ignore: ldih  r5, 0x80
        ldih  r2, 0x80
; 3.2 us after the edge that began the cell. A cell whose sample differs from the
; one before had one edge (a 1), else two (a 0).
samp:   waitd 4                 ; timing: PUSH before it; the host empties the outbox
        rdc   RXD
        ldi   r0, TICK
        bcc   low
        rcl   r3
        setd  6                 ; quiet for 8 us after the last edge: over
        wt0t  RXD
        bcs   quiet
        bra   edge
low:    rcl   r3
        wt1   RXD               ; low: a driver is on
edge:   sett  r0
        mov   r0, r3
        shr   r0
        xor   r0, r3            ; r0 = the last bits, newest in bit 0
        andi  r0, 0xFF
        cmpi  r0, 0x7E
        beq   flag
        andi  r0, 0x7F
        cmpi  r0, 0x7F
        beq   abort
        andi  r0, 0x3F
        cmpi  r0, 0x3E
        beq   samp              ; a stuffed 0
        shr   r0
        bcc   rbit0
        xori  r4, 1
rbit0:  rcr   r1
        shr   r4
        bcc   rcrc
        ldw   r0, 0x8408
        xor   r4, r0
rcrc:   mov   r0, r1
        andi  r0, 0xFF
        bne   samp              ; the marker is still there
        swap  r1                ; r1 = the byte
        inc   r5
        cmpi  r5, 3
        beq   third
        bcc   more
        cmpi  r5, 1
        beq   first
        mov   r2, r1            ; the source
        bra   next
first:  mov   r7, r1            ; the destination: this node or all
        cmpi  r1, NODE_ID
        beq   next
        cmpi  r1, 0xFF
        beq   next
        bra   ignore
third:  swap  r1                ; the type
        beq   ignore
        or    r2, r1
        shl   r1
        bcs   next              ; a control frame: wait for its end
        mov   r1, r7
        call  out
        mov   r1, r2
        bra   more1
more:   mov   r0, r2
        shl   r0
        bcs   next
        cmpi  r5, 4
        bne   more1
        mov   r7, r1            ; the type goes out now: no time for it before
        mov   r1, r2
        swap  r1
        call  out
        mov   r1, r7
more1:  call  out
next:   ldi   r1, 0x80
        bra   samp

flag:   call  fend
        mov   r7, r7
        bne   opened
        inc   r7                ; not just a pulse
opened: ldi   r5, 0
        ldw   r4, 0xFFFF
        bra   next

abort:  ldi   r4, 0
        call  fend
        bra   ignore

; a byte of a record: r1 (changed), r0 changed
out:    andi  r1, 0xFF
        cmpi  r1, 0x7E
        beq   esc
        cmpi  r1, 0x7D
        bne   put
esc:    ldi   r0, 0x7D
        push  r0
        xori  r1, 0x20
put:    push  r1
        ret

; the end of a frame of r5 bytes, FCS included; good only if r4 = FCSOK
fend:   cmpi  r5, 3
        bcs   fret              ; nothing, or too short to have a type
        mov   r0, r2
        shl   r0                ; C = 1: no record
        ldw   r0, FCSOK
        xor   r4, r0            ; Z = 1: good
        bcs   fctl
        ldi   r1, 0
        bne   rec
        addi  r5, -7            ; 5 to 603 bytes and the FCS
        ldw   r0, 599
        cmp   r5, r0
        rcl   r1
rec:    ldi   r0, 0x7E          ; r1 closes a record or is a result
        push  r0
        push  r1
        ret
fctl:   bne   fret
        cmpi  r5, 5             ; a control frame has 3 + 2 bytes
        bne   fret
        cmpi  r7, NODE_ID       ; one to all is never answered
        bne   fret
        mov   r7, r2
fret:   ret
