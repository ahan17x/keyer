; pocsag.s: a POCSAG paging encoder and a pager, at the same time, on one tile.
;
; Thread 0, the encoder, turns pages from its inbox into whole transmissions
; (preamble, then batches of a synchronization codeword and 16 codewords) and
; keys the radio. Thread 1, the pager, follows the received data, checks every
; codeword and reports the pages of PAGER_ID in thread 1's outbox.
; The host starts thread 0 only; thread 0 starts thread 1.
;
; Pins   uo5 (21) transmit data, NRZ, 1 = binary 1; 0 when not sending
;        uo6 (22) transmitter key, 1 while a transmission is on the air
;        ui3 (11) received data, same polarity
; Inbox  (thread 0) a page: N (0-250), identity bits 20:16, 15:8, 7:0,
;        function (0-3), N characters. FF in place of N: end of transmission.
; Outbox (thread 1) 80+f page begins, 00-7F character, E0 damaged codeword,
;        C0 end of page, C1 page given up.
;
; Method. SC, idle, address and message codewords are all 21 information bits
; followed by the same check bits and parity, so `cw` sends any of them from
; its first 21 bits and makes bits 22-32 while it sends. The bit grid is a
; WAITD grid of TXT timer ticks a bit, started afresh in every transmission.
; The pager's bit clock is 16 ticks a bit: an edge on ui3 restarts it, the pin
; is read 8 ticks after the edge would be (24 after a seen edge, then every
; 16). A search is the check of an SC repeated at every bit.
; Bits 1-32 of an undamaged codeword leave 0 (parity bit 0) or 25B (parity
; bit 1) in the remainder modulo (x+1)(x^10+x^9+x^8+x^6+x^5+x^3+1).
;
; Limits. CLK_HZ / BPS from about 480 cycles (all work between two bits is at
; most one bit time) to 16 * 65535. The transmit bit is a whole number of
; cycles, nearest to CLK_HZ / BPS: within 1 in 10^5 at 60 and 50 MHz with 512
; and 1200 bit/s, exact at 262144 Hz with 512. The outbox holds 16 bytes; a
; host that does not empty it holds up the pager, never the encoder.
;
; TASK.md facts: KR34.2-7 (preamble, batch, frames, idle), KR34.8-15
; (codewords, SC, idle), KR34.16-19 (characters, fill), KR34.20 (polarity),
; KR34.21 (rate), KR34.24 (late entry), KR34.25 (two damaged in succession).

.equ CLK_HZ, 60000000
.equ BPS, 512
.equ PREAMBLE, 576
.equ PAGER_ID, 1234567

.equ DOUT, uo5
.equ KEY, uo6
.equ DIN, ui3

.equ TXT, CLK_HZ / BPS / 65535 + 1                      ; transmit ticks a bit
.equ TXP, (2 * CLK_HZ + BPS * TXT) / (2 * BPS * TXT)    ; cycles a tick, rounded
.equ RXP, (CLK_HZ + 8 * BPS) / (16 * BPS)               ; pager: 16 ticks a bit
.assert TXT <= 127, "BPS too low for this clock"
.assert RXP <= 65535, "BPS too low for this clock"

.equ SCH, 0x7CD2
.equ SCL, 0x15D8
.equ IDH, 0x7A89
.equ IDL, 0xC197
.equ FRAME, 0xFE00 + 64 * (PAGER_ID & 7)                ; r3 after the frame's first codeword

        rds   r0
        andi  r0, 0x40
        bne   pager             ; thread 1
        start

; ---------------------------------------------------------------- encoder
; r0:r1 codeword; r2 remainder; r3 loop count; r7 codeword number, 0 to 15
; r6 characters of the page still in the inbox
; waiting:   r4:r5 the address codeword's 21 bits, right aligned; r4 bits 10:8
;            the frame
; a message: r4 character (bit 15 set: function 0), r5 its bits left; r7 bit 7
;            set when its last codeword is built

tx:     pop   r6                ; N of the first page
        ldw   r0, TXP
        sett  r0
        set   KEY
        ldw   r3, PREAMBLE + (PREAMBLE & 1)
pre:    dec   r3                ; odd, so 1, first; ends with a 0
        waitd TXT
        outr  DOUT, r3
        bne   pre
        ldi   r7, 15            ; an SC is due
        bra   head

next:   pop   r6                ; the last codeword was an address
        cmpi  r6, 0xFF
        beq   l1
head:   pop   r4                ; identity 20:16
        pop   r5                ; 15:8
        swap  r5
        pop   r0                ; 7:0
        mov   r1, r0
        andi  r1, 0xF8
        or    r5, r1
        shr   r4
        rcr   r5
        swap  r0
        or    r4, r0
        pop   r0                ; function
        or    r5, r0

have:   call  sync
        mov   r0, r4
        swap  r0
        shl   r0
        xor   r0, r7
        andi  r0, 0x0E          ; its frame?
        beq   addr
        call  idle
        bra   have

addr:   mov   r0, r4
        mov   r1, r5
        call  cw21
        cmpi  r6, 0
        beq   next              ; no message
        ldi   r4, 0
        andi  r5, 3
        bne   m0
        ldi   r4, 1
m0:     call  load
m1:     call  sync
        ldi   r1, 1             ; bit 1 of a message codeword
        ldi   r3, 20
m2:     shr   r4
        rcl   r1
        rcl   r0
        djnz  r5, m3
        call  load
m3:     djnz  r3, m2            ; bound 19
        call  cw21
        cmpi  r7, 0x80
        bcs   m1                ; characters left

        call  sync              ; one idle after a message
        call  idle
        pop   r6
        cmpi  r6, 0xFF
        bne   head
l2:     cmpi  r7, 15            ; end: the last codeword was an idle
        bne   l1
        waitd TXT               ; timing: POP, the end mark is in the inbox
        clr   DOUT
        clr   KEY
        waitd 2 * TXT           ; key 0 for two bits at least
        bra   tx
l1:     call  sync
        call  idle
        bra   l2

; ---------------------------------------------------------------- pager
; r0:r1 the last 32 bits; r2 remainder; r4 character, r7 bits it still needs
; r3 bits to the end of the next SC, negative: -1 at every bit of a search
; r5 page: 0 closed, else 4 (function 0) or 7, and bit 3 last one damaged
; r3 and r5 are 0 from reset

pager:  dec   r3                ; searching
edge:   ldw   r6, RXP           ; an edge: its bit is read now, the next one
        sett  r6                ; one bit and a half after it
        setd  24
        bra   rd
gb:     mov   r6, r1            ; wait for a level other than the last bit, an
        shr   r6                ; edge, or for the middle of the next bit
        bcs   g1
        wt1t  DIN
        bra   g2
g1:     wt0t  DIN
g2:     bcc   edge
same:   setd  16
rd:     rdc   DIN
        rcl   r1
        rcl   r0
        inr   r6, DIN
        xor   r2, r6
        shr   r2
        bcc   p2
        ldw   r6, 0x6EC
        xor   r2, r6
p2:     inc   r3
        beq   sc
        mov   r6, r3
        andi  r6, 0x1F
        bne   gb

        bp0   DIN, w1           ; a codeword ends; its parity bit
        ldw   r6, 0x25B
        xor   r2, r6
w1:     shl   r1                ; C = bit 1
        rcl   r0
        tst   r2, r2
        ldi   r2, 0
        beq   good
        cmpi  r5, 0             ; damaged
        beq   out
        xori  r5, 8
        cmpi  r5, 8
        bcs   giveup            ; the second in succession
        ldi   r6, 0xE0
        push  r6
        bra   chars

sc:     dec   r3                ; an SC is due: 32 bits after the batch,
        ldw   r6, SCH           ; or searching, at every bit
        cmp   r0, r6
        bne   nosc
        ldw   r6, SCL
        cmp   r1, r6
        bne   nosc
        ldw   r3, 0 - 544
        ldi   r2, 0
        bra   gb
nosc:   cmpi  r5, 0
        beq   gb
giveup: ldi   r6, 0xC1
        push  r6
        ldi   r5, 0
        bra   out

good:   bcs   msg
        cmpi  r5, 0             ; address or idle: the page ends
        beq   w2
        ldi   r6, 0xC0
        push  r6
        ldi   r5, 0
w2:     ldw   r6, FRAME         ; our frame: 0 or 32
        xor   r6, r3
        cmpi  r6, 33
        bcc   out
        ldw   r6, PAGER_ID >> 5
        cmp   r0, r6
        bne   out
        swap  r1
        xori  r1, (PAGER_ID >> 3 & 3) << 6
        andi  r1, 0xF0
        cmpi  r1, 0x40
        bcc   out
        shr   r1
        shr   r1
        shr   r1
        shr   r1                ; the function
        ldi   r5, 7
        bne   w3
        ldi   r5, 4
w3:     mov   r7, r5
        ldi   r4, 0
        ori   r1, 0x80
        push  r1
        bra   out

msg:    andi  r5, 7
        beq   out
chars:  ldi   r2, 20            ; bits 2-21, whatever bit 1 is
        ldi   r6, 2
ch1:    shl   r1
        rcl   r0
        rcr   r4
        djnz  r7, ch2
        swap  r4                ; a character is complete
        shr   r4
        ldi   r7, 7
        tst   r5, r6
        bne   ch3
        ldi   r7, 4
        shr   r4
        shr   r4
        shr   r4
ch3:    push  r4
        ldi   r4, 0
ch2:    djnz  r2, ch1

out:    waitd 0                 ; timing: PUSH, the host empties the outbox
        bra   same              ; the middle of the next bit: no edge taken

; ---------------------------------------------------------------- encoder: subroutines

load:   cmpi  r6, 0             ; the next character; r4 = 0: 7 bits, else 4
        beq   fill
        dec   r6
        cmpi  r4, 0
        pop   r4
ld0:    ldi   r5, 7
        beq   ld1
        ldi   r5, 4
        ldih  r4, 0x80
ld1:    ret
fill:   ori   r7, 0x80          ; none left: this codeword is the last
        cmpi  r4, 0             ; 7 bits: 0
        beq   ld0
        ldi   r4, 0x0C          ; 4 bits: a space
        bra   ld0

sync:   inc   r7                ; next codeword; an SC before the first
        andi  r7, 15
        bne   ld1
        ldw   r0, SCH
        ldw   r1, SCL
        bra   cw
idle:   ldw   r0, IDH
        ldw   r1, IDL
        bra   cw
cw21:   ldi   r3, 11            ; left align 21 bits
cl:     shl   r1
        rcl   r0
        djnz  r3, cl
cw:     ldi   r2, 0             ; send bits 1-21 of r0:r1, check bits, parity
        ldi   r3, 21
c1:     shl   r1
        rcl   r0
        waitd TXT               ; timing: POP, the host keeps the inbox filled within a transmission
        wrc   DOUT
        bcc   c2
        xori  r2, 1
c2:     shr   r2
        bcc   c3
        xori  r2, 0xEC          ; 6EC: (x+1) times the generator, x^10 in bit 0
        swap  r2
        xori  r2, 0x06
        swap  r2
c3:     djnz  r3, c1
        mov   r0, r2            ; bit 10 is the parity bit; when it is 1 the
        swap  r0                ; check bits are off by the generator less x^0
        andi  r0, 0x04
        beq   c4
        xori  r2, 0xB7
c4:     ldi   r3, 11
c5:     shr   r2
        waitd TXT
        wrc   DOUT
        djnz  r3, c5
        ret
