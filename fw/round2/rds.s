; rds.s: RDS baseband codec (R2-18), encoder and decoder at the same time.
;
; Thread 0 sends: it takes whole groups from its inbox, adds the checkwords and
; offset words, codes the bits differentially and sends them as biphase symbols
; on TX. Thread 1 receives: it finds the bit clock, the block and the group
; sync on RX and writes one record per block to its own outbox.
;
; Pins   TX = uo5 (pin 21) out, RX = ui3 (pin 11) in, plain logic (KR18.22).
; Rate   1187.5 bit/s (KR18.1), all timing from CLK_HZ.
;
; Host   Start thread 0 at address 0; it starts thread 1 (PC1 = 0 as after
;        reset). Inbox 0: groups of 8 bytes, block 1 to 4, high byte first.
;        The next group must be there before the last one has been sent; else
;        TX goes low and the next group starts anew as after reset.
;        Outbox 1 (outbox 0 stays empty), one record per block while in sync:
;          right block  status, word high byte, word low byte; status 0 A, 1 B,
;                       2 C, 4 C', 3 D
;          wrong block  0x80 + place in the group (0 to 3)
;        The host must keep outbox 1 from filling up (16 bytes, five blocks):
;        a full one stops the receiver.
;
; Limits (J: the task sheet's)
;   TX: first bit half a bit after the first byte; edges on the timer's grid,
;       one cycle of jitter; no gap between blocks and groups (KR18.6).
;   RX: either polarity (KR18.3). The bit clock follows every mid-symbol edge
;       and runs on over missing ones; it is given up, with the sync, after
;       about 16 missing edges in a row. Sync is two valid offsets in group
;       order 1 to 6 blocks apart (KR18.15, KR18.17), the newest two single
;       ones being remembered; it is given up at the LOSE-th wrong block in a
;       row (J: 11 to 50, KR18.16). A record is out within 1/4 bit of the end
;       of its block's last bit. Errors are never corrected.
;   CLK_HZ from 1.3 to 61 MHz, where half a bit rounds well enough (.assert).
;
; Facts relied on: KR18.1 rate, KR18.2 edge tolerance, KR18.3 differential
; coding, KR18.4 biphase symbol, KR18.5 to KR18.7 group, block and version,
; KR18.8 to KR18.10 checkword and offsets, KR18.13 examples, KR18.14 syndrome,
; KR18.15 to KR18.18 sync and its loss, KR18.22 and KR18.23 line and start.

.equ CLK_HZ, 60000000
.equ TX, uo5
.equ RX, ui3
.equ LOSE, 16                           ; wrong blocks in a row that end the sync
.equ HALF, (2*CLK_HZ + 2375) / 4750     ; half a bit, in cycles (rounded)
.equ QUART, (CLK_HZ + 2375) / 4750      ; a quarter of a bit
.equ TAIL, CLK_HZ / 240000              ; about 8.4 us, in slots (KR18.2)
.assert CLK_HZ >= 1300000, "CLK_HZ below 1.3 MHz: too few slots in a bit"
.assert TAIL <= 255, "CLK_HZ above 61 MHz"
.assert (HALF*2375 - CLK_HZ) * 9500 < CLK_HZ, "bit rate more than 0.125 bit/s low"
.assert (CLK_HZ - HALF*2375) * 9500 < CLK_HZ, "bit rate more than 0.125 bit/s high"

; Checkword arithmetic is on 10-bit values in bits 15:6 of a register, so that
; the top bit shifts out into C. Offset words end in 00, so there each is one
; high byte with a low byte of 0.
.equ POLY, (0x5B9 & 0x3FF) << 6         ; g(x) without x^10 (KR18.9)
.equ X26, 0x3B80                        ; x^26 mod g(x): takes out the bit that leaves
.equ OFS_A, 0x0FC >> 2                  ; KR18.10
.equ OFS_B, 0x198 >> 2
.equ OFS_C, 0x168 >> 2
.equ OFS_C1, 0x350 >> 2                 ; C'
.equ OFS_D, 0x1B4 >> 2

        rds   r0                        ; both threads start here
        andi  r0, 0x40                  ; thread id
        bne   rx
        start

; ---------------------------------------------------------------- transmitter
; r1 bits to send, first in bit 15   r2 checkword   r3 bit count
; r4 bit 0: encoded bit              r5 offset      r6 word's high byte   r7 return

tx:     clr   TX
        ldi   r4, 0                     ; the encoded bit before the first is 0
txwait: bfe   txwait
        ldw   r0, HALF
        sett  r0
group:  ldi   r5, OFS_A
        call  block
        ldi   r5, OFS_B
        call  block
        ldi   r5, OFS_C
        andi  r6, 0x08                  ; B0, bit 11 of block 2 (KR18.7)
        beq   third
        ldi   r5, OFS_C1
third:  call  block
        ldi   r5, OFS_D
        call  block
        bfne  group
        waitd 1                         ; nothing to send: end the last symbol
        bra   tx

block:  rdlr  r7
        pop   r6
        mov   r1, r6
        swap  r1
        pop   r0
        or    r1, r0
        ldi   r2, 0
        ldi   r3, 16
info:   mov   r0, r1                    ; checkword: one step per information bit
        xor   r0, r2
        shl   r2
        shl   r0
        bcc   info1
        ldw   r0, POLY
        xor   r2, r0
info1:  call  send
        djnz  r3, info
        mov   r1, r5
        swap  r1
        xor   r1, r2
        ldi   r3, 10
check:  call  send
        djnz  r3, check
        jmpr  r7

send:   shl   r1                        ; send the data bit in bit 15 of r1
        bcc   send1
        xori  r4, 1
send1:  waitd 1                         ; timing: the host has the next group in the inbox before it is needed
        outr  TX, r4
        xori  r4, 1
        waitd 1
        outr  TX, r4
        xori  r4, 1
        ret

; ---------------------------------------------------------------- receiver
; r3:r2 bits 31:6: the last 26 data bits, so r3 is the information word
; r4 bits 15:6: their remainder mod g(x): the offset word of a right block
; r7 bit 0: level of the last symbol's first half; the rest counts missing edges
; r5, r6: per state. r0, r1: scratch

; The bit clock. A level held for a whole bit ends in the middle of a symbol.
rx:     ldi   r5, 0
        sett  r5                        ; timer off: the deadline never comes
        setd  1
        call  edge
        ldw   r1, QUART
rx1:    sett  r1
        setd  3                         ; 3/4 bit
        call  edge
        bcc   rx1                       ; half a bit: start again from this edge
        setd  2                         ; 5/4 bit
        call  edge
        bcs   rx                        ; no edge: no signal
        sett  r1
        setd  2
        inr   r7, RX
        xori  r7, 1
        ldi   r2, 0
        ldi   r3, 0
        ldi   r4, 0
        ldi   r5, 26
fill:   call  getbit                    ; no test before 26 bits are in
        djnz  r5, fill
        bra   hunt

; Search. r5, r6: the last two valid offsets seen (r5 the newer), 0 for none:
;   7:0  32 * place + phase, plus 1 a bit; the phase runs from 6 to 31, so that
;        the place counts on every 26 bits (bit 7 does not matter)
;   15:8 age, overflows after more than 156 and less than 182 bits
giveup: ldi   r6, 0                     ; (r5 is 0 here)
        bra   search
hunt:   ldi   r5, 0
        ldi   r6, 0
        bra   test
search: call  getbit
test:   call  older
        call  older
        call  offset
        cmpi  r0, 4
        beq   search
        swap  r0
        shr   r0
        shr   r0
        shr   r0
        ori   r0, 6                     ; 32 * place + 6: what a match shows now
        ldih  r0, 89
        mov   r1, r0
        xor   r1, r5
        andi  r1, 0x7F
        beq   found
        mov   r1, r0
        xor   r1, r6
        andi  r1, 0x7F
        beq   found
        mov   r6, r5
        mov   r5, r0
        bra   search

; In sync. r5 bits to go; r6 7:0 0x80 + place, 15:8 256 - LOSE + wrong blocks
found:  call  offset
        mov   r6, r0
        ori   r6, 0x80
        bra   right
sync:   ldi   r5, 26
sync1:  call  getbit
        djnz  r5, sync1
        call  offset
        xor   r0, r6
        andi  r0, 7
        bne   wrong
right:  ldih  r6, 256 - LOSE
        push  r1
        mov   r0, r3
        swap  r0
        push  r0
        push  r3
        bra   place
wrong:  push  r6
        ldw   r0, 0x0100
        add   r6, r0
        bcs   giveup
place:  inc   r6
        mov   r0, r6
        andi  r0, 3
        bne   sync
        addi  r6, -4
        bra   sync

; The next data bit, into r2, r3 and r4. Called with the deadline at the start
; of a symbol; returns so for the next symbol, when this one has ended, even if
; the edge timed was 8.77 us early.
getbit: waitd 1                         ; timing: PUSH waits only if the host leaves the outbox full
        inr   r0, RX                    ; the first half's level
        ldw   r1, QUART
        setd  2                         ; the middle is due in 1/4 bit, wait for 1/2
        bne   high
        wt1t  RX
        bra   middle
high:   wt0t  RX
middle: sett  r1
        bcs   missed
        setd  1
        cmpi  r7, 2
        bcs   shift
        addi  r7, -2
        bra   shift
missed: addi  r7, 4                     ; 1/4 bit past the middle: deadline 0, not 1
        cmpi  r7, 64
        bcc   rx                        ; no signal
shift:  shl   r4
        bcc   shift1
        ldw   r1, POLY
        xor   r4, r1
shift1: shl   r2
        rcl   r3
        bcc   shift2                    ; the bit that leaves the 26
        ldw   r1, X26
        xor   r4, r1
shift2: xor   r0, r7                    ; data = this first half XOR the last
        andi  r0, 1
        beq   shift3
        xori  r7, 1
        xori  r2, 0x40
        xori  r4, 0x40
shift3: waitd 1
        delay TAIL
        ret

; Wait until RX changes, or the deadline (C = 1)
edge:   bp1   RX, edge1
        wt1t  RX
        ret
edge1:  wt0t  RX
        ret

; One bit on for the offset in r5, then exchange r5 and r6
older:  mov   r1, r5
        beq   older2
        ldw   r0, 0x0101
        add   r1, r0
        bcs   older1
        mov   r0, r1
        andi  r0, 0x1F
        bne   older2
        addi  r1, 6
        bra   older2
older1: ldi   r1, 0
older2: mov   r5, r6
        mov   r6, r1
        ret

; Which offset is in r4: r1 = status, r0 = place, or r0 = 4 for none
offset: mov   r0, r4
        swap  r0
        ldi   r1, 0
        cmpi  r0, OFS_A
        beq   valid
        ldi   r1, 1
        cmpi  r0, OFS_B
        beq   valid
        ldi   r1, 3
        cmpi  r0, OFS_D
        beq   valid
        ldi   r1, 2
        cmpi  r0, OFS_C
        beq   valid
        ldi   r1, 4
        cmpi  r0, OFS_C1
        beq   primed
        ldi   r0, 4
        ret
primed: ldi   r0, 2
        ret
valid:  mov   r0, r1
        ret
