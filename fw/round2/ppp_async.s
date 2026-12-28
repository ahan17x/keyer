; ppp_async.s - one end of a PPP link on an asynchronous line
;
; PPP in HDLC-like framing (RFC 1662), full duplex, 8N1 at 115200 baud.
; Thread 0 frames the host's packets and sends them on TXD; thread 1,
; independently, receives the peer's frames on RXD, checks them and gives
; their contents and a verdict to the host.
;
; Pins    uo5 (21) TXD   to the peer, mark (1) when idle
;         ui3 (11) RXD   from the peer, mark when idle
;         uo6 (22) GOOD  0 after reset, inverted once per good frame received
;
; Host    Start thread 0 only, at address 0; it starts thread 1.
;   Inbox 0: per packet, length low, length high, then that many octets
;     (Protocol and Information, 2 to 1502). The firmware adds the flags,
;     FF 03, the FCS and the escapes. If the host pauses, TXD stays at mark.
;   Outbox 1: the octets of Protocol and Information of each frame, as they
;     come, an octet E5 as E5 E5; at the closing flag E5 and a code:
;       01 good   02 FCS error   03 invalid (fewer than 4 octets, an abort
;       7D 7E, or a 0 stop bit)   04 good FCS but not FF 03
;     After 02, 03 or 04 the host throws the frame's octets away.
;   Outbox 0 and inbox 1 are not used.
;
; Choices where the rules leave room
;   - Characters before the first flag are ignored.
;   - A flag with a 0 stop bit is still a flag. It makes the frame it closes
;     invalid; if it closes nothing, the frame it opens.
;   - After 7D the next octet of 20 or more is XORed with 20, 7D included;
;     a flag is a flag there too (an abort).
;
; Limits  The host must empty outbox 1 as it fills: a full outbox stops the
;   receiver. The divider is CLK_HZ / 115200 rounded to a cycle. The octet
;   work has to fit in one bit, which the .assert states.
;
; TASK.md facts relied on: KR1.1 to KR1.14, KR1.20 to KR1.23.

.equ CLK_HZ, 60000000
.equ BAUD,   115200
.equ BIT,    (CLK_HZ + BAUD / 2) / BAUD         ; one bit, T
.equ BIT15,  (3 * CLK_HZ + BAUD) / (2 * BAUD)   ; 1.5 T
.assert BIT >= 200, "CLK_HZ too low: the work on an octet does not fit in a bit"
.assert BIT15 <= 32767, "CLK_HZ too high"

.equ TXD,  uo5
.equ RXD,  ui3
.equ GOOD, uo6

.equ FLAG,   0x7E
.equ ESCAPE, 0x7D
.equ MARKER, 0xE5       ; before a code in the outbox
.equ POLY,   0x8408
.equ FCS_FF03, 0x3DE3   ; the FCS register after FFFF and the octets FF 03
.equ FCS_OK, 0xF0B8     ; ... after a whole good frame

; state of the frame being received, r6 of thread 1
.equ ESC,    1          ; the last octet was 7D
.equ BAD,    2          ; a character had a 0 stop bit
.equ SOME,   4          ; something came after the opening flag
.equ NOTUS,  8          ; the first two octets are not FF 03
.equ HUNT,   16         ; no flag yet

        rds   r0
        andi  r0, 0x40          ; which thread is this?
        bne   rx
        set   TXD
        start

; ---------------------------------------------------------------- thread 0
; r0 octet  r1 character being sent  r2 loop count  r3 FCS
; r4 octets left, then the FCS sent  r5 POLY  r6 BIT  r7 return address
        ldw   r6, BIT
        ldw   r5, POLY
packet: pop   r4                ; length
        pop   r0
        swap  r0
        or    r4, r0
        ldi   r1, FLAG
        call  putc
        ldi   r1, 0xFF
        call  putc
        ldi   r1, ESCAPE
        call  putc
        ldi   r1, 0x23          ; 03, escaped
        call  putc
        ldw   r3, FCS_FF03
body:   cmpi  r4, 0
        beq   fcs
        pop   r0
        call  octet
        dec   r4
        bra   body
fcs:    not   r3
        mov   r4, r3
        mov   r0, r4            ; low byte first
        call  octet
        mov   r0, r4
        swap  r0
        call  octet
        ldi   r1, FLAG
        call  putc
        bra   packet

; octet: take r0[7:0] into the FCS and send it, escaped if it must be
octet:  rdlr  r7
        andi  r0, 0xFF
        xor   r3, r0
        ldi   r2, 8
oct1:   shr   r3
        bcc   oct2
        xor   r3, r5
oct2:   djnz  r2, oct1
        cmpi  r0, 0x20
        blo   oct3
        cmpi  r0, ESCAPE
        beq   oct3
        cmpi  r0, FLAG
        bne   oct4
oct3:   ldi   r1, ESCAPE
        call  putc
        xori  r0, 0x20
oct4:   mov   r1, r0
        call  putc
        jmpr  r7

; putc: send the character r1[7:0]; returns at the end of its stop bit
putc:   sett  r6
        clr   TXD
        ldi   r2, 8
putc1:  shr   r1
        waitd 1
        wrc   TXD
        djnz  r2, putc1
        waitd 1
        set   TXD
        waitd 1
        ret

; ---------------------------------------------------------------- thread 1
; r0 octet  r1 r2 scratch  r3 FCS  r4 octets of this frame
; r5 the last two octets, {older, newer}  r6 state  r7 BIT
;
; Each bit is sampled in its middle, 1.5 T, 2.5 T ... after the start edge.
; An octet is worked on between its last data bit and its stop bit; a flag
; after its stop bit, before the next start edge can come.
rx:     ldw   r7, BIT
        ldi   r6, HUNT
newfrm: ldw   r3, 0xFFFF
        ldi   r4, 0
next:   wt1   RXD               ; the end of a 0 stop bit
        wt0   RXD
        ldw   r1, BIT15
        sett  r1
        ldi   r0, 0x80          ; the 1 comes out after eight bits
        waitd 1
        sett  r7
        bra   samp
nxbit:  waitd 1
samp:   rdc   RXD
        rcr   r0
        bcc   nxbit
        swap  r0

        cmpi  r0, FLAG
        beq   flag
        mov   r1, r6
        andi  r1, HUNT
        bne   ignore
        cmpi  r0, 0x20
        blo   stop              ; put in on the way: dropped
        ori   r6, SOME
        mov   r1, r6
        andi  r1, ESC
        beq   plain
        xori  r6, ESC
        xori  r0, 0x20
        bra   data
plain:  cmpi  r0, ESCAPE
        bne   data
        ori   r6, ESC
        bra   stop

data:   xor   r3, r0            ; FCS
        ldw   r1, POLY
        ldi   r2, 8
data1:  shr   r3
        bcc   data2
        xor   r3, r1
data2:  djnz  r2, data1

        swap  r5                ; r1 = the older of the two held octets,
        mov   r1, r5            ; r5 = {the newer, this one}
        andi  r1, 0xFF
        xor   r5, r1
        or    r5, r0

        inc   r4
        ldi   r2, 0xFF
        cmpi  r4, 1
        beq   addr
        ldi   r2, 0x03
        cmpi  r4, 2
        beq   addr
        cmpi  r4, 5             ; r1 is octet r4 - 2: give out from the third
        blo   stop
        push  r1
        cmpi  r1, MARKER
        bne   stop
        push  r1
        bra   stop
addr:   cmp   r0, r2
        beq   stop
        ori   r6, NOTUS

stop:   waitd 1                 ; timing: PUSH, the host empties the outbox promptly
        rdc   RXD
        bcs   next
        ori   r6, BAD | SOME
        bra   next

ignore: waitd 1
        bra   next

flag:   waitd 1
        inr   r0, RXD           ; its stop bit
        mov   r1, r6
        andi  r1, SOME
        bne   close
        xori  r0, 1             ; empty: a 0 stop bit spoils the frame it opens
        shl   r0                ; (BAD = 2)
        mov   r6, r0
        bra   newfrm

close:  ldi   r2, 3
        cmpi  r0, 0
        beq   verd
        mov   r1, r6
        andi  r1, ESC | BAD
        bne   verd
        cmpi  r4, 4
        blo   verd
        ldi   r2, 2
        ldw   r1, FCS_OK
        cmp   r3, r1
        bne   verd
        ldi   r2, 4
        andi  r6, NOTUS
        bne   verd
        ldi   r2, 1
        inr   r1, GOOD
        xori  r1, 1
        outr  GOOD, r1
verd:   ldi   r1, MARKER
        push  r1
        push  r2
        ldi   r6, 0
        bra   newfrm
