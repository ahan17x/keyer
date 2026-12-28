; x10_plc.s - an X-10 power line controller behind a TW523 two-way interface
;
; Sends X-10 codes for the host, each bit timed from its own mains zero
; crossing, listens to the TW523's receive output all the time, tells the host
; whether the line carried its code, and hands over every code it hears from
; others. Thread 0 only; thread 1 is free.
;
; Pins
;   ui3 (11) ZC  in   60 Hz square wave; every edge begins a half cycle
;   ui4 (12) RX  in   "X-10 received": 1 at rest, low = binary 1 (KR15.23)
;   uo5 (21) TX  out  transmit envelope: high = 120 kHz burst (KR15.6)
;
; Host interface: thread 0's inbox and outbox
;   command  3 bytes: house code (0..15), key code (0..31), n blocks (2..8).
;            The codes are the printed bits, first bit most significant.
;            Commands queue in the inbox and are sent in order.
;   records  0x20             sent; every block RX gave was the one sent
;            0x21             sent; RX gave no block, or a different or bad one
;            0x10+house, key  a good block from someone else
;            0x30             a bad block from someone else
;
; Each half cycle (ZC edge at 0)
;   0, 2.778, 5.556 ms   TX up for 1 ms if the bit is a 1 (KR15.3, 4, 7 to 9)
;   0.6 ms               RX is read, once (KR15.24 to KR15.26)
;   6.6 ms on            the sample goes through the receiver, records are
;                        pushed, the next half cycle's bit is made ready
; (KR15.1, KR15.2: edges come up to 100 us late, so nothing is timed from an
; earlier edge.) A block is 1110 and nine bits, each true then complemented
; (KR15.10 to KR15.14). A transmission is n blocks with no gap (KR15.18,
; KR15.20) and starts on either edge (KR15.36), after 6 whole half cycles
; without a burst of ours, a 1 on RX or any part of a block (KR15.19, KR15.30,
; KR15.31). Our own blocks come back on RX (KR15.29, KR15.22, KR15.27) and are
; compared with what was sent; where in the run they come does not matter
; (KR15.28).
;
; Limits
;   - A block that begins on RX during a transmission and is not over when the
;     transmission is counts as a different one (0x21); it gives no record of
;     its own. If RX has one or two 1s at the very end, the record waits until
;     it is clear whether they begin a block (at most 2 half cycles).
;   - The host must read the outbox: with 16 bytes unread the thread stops at
;     the next record, TX low, and hears nothing until there is room.
;   - n outside 2..8 and the codes 0x0F and 0x19 (KR15.33) are not checked for.
;   - CLK_HZ from 300 kHz up to 65535 * 50000 (the tick is 20 us), a multiple
;     of 50000.
;
; Registers
;   r0 RX sample, 1 = binary 1      r1 scratch
;   r2 the command: 1, then 1hhhh, then 1hhhhkkkkk
;   r3 what is left to send: blocks after this one * 32 + half cycles after
;      this one (21..0); n * 32 before the first; 0 = no command
;   r4 block on RX: 1, then its true bits shifted in: 1hhhhkkkkk at the end
;   r5 place in RX: 0..2 = 1s in a row, 3 = start code's 0 is next,
;      4..21 = data half cycles
;   r6 flags, below                 r7 bit 0 = TX in the next half cycle

.equ CLK_HZ, 60000000

.equ ZC, ui3
.equ RX, ui4
.equ TX, uo5

.equ TICK, CLK_HZ / 50000              ; 20 us
.equ LAT, 12                           ; cycles from a ZC edge to TX, less the ticks waited
.equ T_RX, (CLK_HZ * 3 / 5000 - LAT + TICK / 2) / TICK    ; 0.6 ms
.equ T_ON, 50                                             ; 1 ms
.equ T_B, (CLK_HZ / 360 - LAT + TICK / 2) / TICK          ; 2.778 ms
.equ T_C, (CLK_HZ / 180 - LAT + TICK / 2) / TICK          ; 5.556 ms
.assert CLK_HZ >= 300000, "x10_plc: CLK_HZ below 300 kHz"
.assert CLK_HZ % 50000 == 0, "x10_plc: CLK_HZ must be a multiple of 50 kHz"

.equ QUIET, 0x07                       ; free half cycles in a row, up to 6
.equ FREE, 6
.equ ACTIVE, 0x08                      ; a transmission is on
.equ BAD, 0x10                         ; the block on RX has an equal pair
.equ OWN, 0x20                         ; the block on RX began while we sent
.equ GOT, 0x40                         ; RX gave our block during the transmission
.equ ERR, 0x80                         ; RX gave another or a bad one

.equ START_LEN, 3                      ; 1s in the start code
.equ BLOCK, 22                         ; half cycles in a block

        clr   TX
        ldi   r2, 1
        ldi   r3, 0
        ldi   r5, 0
        ldi   r6, 0
        ldi   r7, 0

; ---- one half cycle: wait for the ZC edge, send, sample
edge:   ldw   r1, TICK
        bp1   ZC, high
        wt1   ZC
        outr  TX, r7
        bra   go
high:   wt0   ZC
        outr  TX, r7
go:     sett  r1
        waitd T_RX
        inr   r0, RX
        waitd T_ON - T_RX
        clr   TX
        waitd T_B - T_ON
        outr  TX, r7
        waitd T_ON
        clr   TX
        waitd T_C - T_B - T_ON
        outr  TX, r7
        waitd T_ON
        clr   TX
        xori  r0, 1                    ; low on RX is a binary 1

; ---- was it a free half cycle? (r5 is still the place before this one)
        mov   r1, r6
        andi  r1, ACTIVE
        or    r1, r0
        bne   busy
        cmpi  r5, START_LEN
        bcc   busy                     ; part of a block
        mov   r1, r6
        andi  r1, QUIET
        cmpi  r1, FREE
        beq   rx
        inc   r6
        bra   rx
busy:   andi  r6, ~QUIET & 0xFF

; ---- receiver
rx:     cmpi  r5, START_LEN + 1
        bcc   body
        cmpi  r0, 0
        bne   one
        cmpi  r5, START_LEN
        beq   count                    ; 1 1 1 0: the start code
        ldi   r5, 0
        bra   tx
one:    cmpi  r5, START_LEN
        beq   tx                       ; a 1 more: the last three count
        cmpi  r5, 0
        bne   count
        andi  r6, ~(BAD | OWN) & 0xFF  ; perhaps the first half cycle of a block
        mov   r1, r6
        andi  r1, ACTIVE
        beq   count
        ori   r6, OWN
count:  inc   r5
        ldi   r4, 1
        bra   tx

body:   mov   r1, r5
        shr   r1
        bcs   compl
        shl   r4                       ; the true half cycle of a bit
        or    r4, r0
        bra   step
compl:  mov   r1, r4                   ; the complemented one
        xor   r1, r0
        shr   r1
        bcs   step
        ori   r6, BAD
step:   inc   r5
        cmpi  r5, BLOCK
        bne   tx

        ldi   r5, 0                    ; the block is over
        mov   r1, r6
        andi  r1, OWN
        beq   other
        cmp   r4, r2
        bne   differ
        mov   r1, r6
        andi  r1, BAD
        bne   differ
        ori   r6, GOT
        bra   tx
differ: ori   r6, ERR
        bra   tx
other:  mov   r1, r6
        andi  r1, BAD
        bne   badrec
        mov   r1, r4
        shr   r1
        shr   r1
        shr   r1
        shr   r1
        shr   r1                       ; 1hhhh = 0x10 + house
        push  r1
        andi  r4, 0x1F
        push  r4
        bra   tx
badrec: ldi   r1, 0x30
        push  r1

; ---- transmitter: make r7 for the next half cycle
tx:     mov   r1, r6
        andi  r1, ACTIVE
        beq   idle
        cmpi  r3, 0
        bne   send
        cmpi  r5, 0                    ; the last half cycle is out
        beq   report
        cmpi  r5, START_LEN
        bcs   low                      ; 1s on RX: a block or not?
        ori   r6, ERR                  ; a block out of step with ours
report: mov   r1, r6
        andi  r1, GOT | ERR
        cmpi  r1, GOT
        ldi   r1, 0x20
        beq   result
        ldi   r1, 0x21
result: push  r1
        andi  r6, ~ACTIVE & 0xFF
        ldi   r2, 1

idle:   cmpi  r3, 0
        bne   ready
        popnb r1
        bcc   low
        cmpi  r2, 1
        beq   house
        cmpi  r2, 0x20
        bcs   key
        swap  r1                       ; n * 32
        shr   r1
        shr   r1
        shr   r1
        mov   r3, r1
        bra   idle
house:  andi  r1, 0x0F
        ori   r1, 0x10
        mov   r2, r1
        bra   idle
key:    swap  r2                       ; 1hhhh * 32
        shr   r2
        shr   r2
        shr   r2
        andi  r1, 0x1F
        or    r2, r1
        bra   idle

ready:  mov   r1, r6
        andi  r1, QUIET
        cmpi  r1, FREE
        bne   low
        andi  r6, ~(GOT | ERR) & 0xFF
        ori   r6, ACTIVE
send:   mov   r1, r3
        andi  r1, 31
        bne   same
        addi  r3, BLOCK - 32           ; the next block
same:   dec   r3
        mov   r1, r3
        andi  r1, 31                   ; half cycles after this one: 21..0
        cmpi  r1, BLOCK - 4
        bcs   data
        beq   low                      ; start code: 1 1 1 0
        ldi   r7, 1
        jmp   edge
low:    ldi   r7, 0
        jmp   edge
data:   mov   r7, r2                   ; odd: the true bit, even: its complement
        shr   r1
        bcs   true
        not   r7
true:   inc   r1
        bra   shift
bits:   shr   r7
shift:  djnz  r1, bits                 ; bound 9
        jmp   edge
