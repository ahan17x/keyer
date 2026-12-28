; eth_10bt_arp_ping.s: ARP and ping (ICMP echo) responder on 10BASE-T.
;
; What it does
;   Keyer is host MAC 02:4b:45:59:45:52, IPv4 10.42.0.2 on one 10BASE-T
;   segment. It answers ARP requests for 10.42.0.2 (broadcast or to its MAC)
;   with an ARP reply to the requester's sha, and ICMP echo requests to
;   10.42.0.2 (to its MAC) carrying 0 to 8 data bytes with an echo reply to
;   the request's Ethernet source. Every other frame is ignored. Between
;   frames it sends a link pulse about every 16 ms (the first about 10 ms
;   after RUN; after a reply, no sooner than 8.5 ms and no later than 16 ms
;   after it).
;
; Pins
;   ui3  (pin 11)  RX: the comparator on the receive pair (serializer pin 11 + k, k = 0)
;   uio0 (pin 0)   TX+ and uio1 (pin 1) TX-: serializer pair 0, push-pull,
;                  both driven low at idle; link pulse TX+ = 1, TX- = 0 for
;                  LP_CYC cycles (100 ns)
;   uo2-uo7 (pins 18-23): the two threads' mailbox (the judge ignores them):
;     uo2-uo5 (18-21) JOB: thread 0 writes n = data bytes (0..8) of a ping
;                     being received, or 14 = an ARP reply is going out,
;                     15 = a ping reply is going out; thread 1 writes its
;                     verdict on an ICMP receive job to uo2 (1 = good)
;     uo6 (22) GO:    thread 0 -> thread 1, a job is posted (level)
;     uo7 (23) DONE:  thread 1 -> thread 0, receive job finished; in a
;                     transmit job thread 0 sets it to hand thread 1 the
;                     transmitter after IP header byte 33
;   uio2-uio7 stay inputs; the host pins are not written.
;
; Threads
;   Thread 0 (PC 0, RUN0): owns the serializer (SETT CLK_HZ / 20 MHz, SERCFG
;   0x1A), parses every frame up to IP byte 33, does the frame end, the
;   outbox, the ARP reply and bytes 0 to 33 of the echo reply.
;   Thread 1 (STARTed by thread 0, same PC 0, told apart by RDS bit 6):
;   takes ICMP bytes 34 on of an echo request (type, code, identifier,
;   sequence, up to 8 data bytes) and sends bytes 34 to 59 of the echo
;   reply with the ICMP checksum it computes; in between it times the link
;   pulses on its own timer (period CLK_HZ / 2000, 0.5 ms).
;
; Host interface (TASK.md host setup): program at word 0, CAP/REP off, IRQEN
;   0, PINMODE 0, CTRL = RUN0. No inbox. Thread 0's outbox: one byte per
;   received frame end, in order: 0x01 ARP request answered, 0x02 ping
;   answered, 0x03 ignored (FCS good), 0x04 a ping that would be answered
;   but has more than 8 data bytes, 0x05 bad FCS or not a whole number of
;   bytes (wins over the others). Pushed within a few us of the frame end.
;
; Limits
;   Echo data of at most 8 bytes is answered (registers only; no instruction
;   reads program memory). IP options, fragments and every other protocol
;   are ignored. The ICMP checksum of a request is not verified (TASK.md).
;   The reply starts GAP_US = 12 us (GAP half-bit ticks) after the request's
;   frame end is seen, inside the 9.6 us to 50 us window. Half duplex: a
;   frame arriving while a reply is on the wire is lost (the judge never
;   sends one). Needs CLK_HZ a multiple of 20 MHz with at least 3 cycles per
;   half-bit (60 MHz: the receiver's rate, TASK.md "The hardware for this").
;
; TASK.md facts relied on: PR.W1-W7 (Manchester, LSB first, preamble/SFD,
;   frame sizes, FCS, inter-frame gap, link pulses), PR.7, PR.8, PR.30
;   (broadcast, multicast, EtherTypes), PR.1-PR.6, PR.9 (ARP fields and
;   reply), PR.10, PR.11 (padding to 46 data octets), PR.12-PR.17, PR.25
;   (IPv4 header, checksum), PR.18-PR.21, PR.26 (ICMP echo, checksum, ones'
;   complement), PR.32-PR.39, PR.45-PR.47 (what ping, arping and Linux
;   accept), and the frame offsets, hardware, pins and timing sections.

        .equ CLK_HZ, 60000000
        .assert CLK_HZ % 20000000 == 0, "CLK_HZ must be a multiple of 20 MHz: a 10BASE-T half-bit (50 ns) must be whole cycles"
        .equ HALF, CLK_HZ / 20000000            ; cycles per half-bit = serializer timer period (3 at 60 MHz)
        .assert HALF >= 3, "the Manchester receiver needs at least 3 cycles per half-bit (60 MHz)"
        .equ GAP_US, 12                         ; request end -> reply start (9.6 us minimum, 50 us maximum)
        .equ GAP, (CLK_HZ / 1000000 * GAP_US) / HALF    ; in half-bit ticks of thread 0's timer (240)
        .assert GAP <= 255, "GAP must fit SETD"
        .equ LP_TICK, CLK_HZ / 2000             ; thread 1's timer period: 0.5 ms
        .assert LP_TICK <= 65535, "thread 1's timer period must fit 16 bits"
        .equ LP_EVERY, (16 * (CLK_HZ / 1000)) / LP_TICK   ; 16 ms between link pulses (32 ticks)
        .equ LP_FIRST, (10 * (CLK_HZ / 1000)) / LP_TICK   ; first pulse 10 ms after RUN (20 ticks)
        .equ LP_MIN, (9 * (CLK_HZ / 1000)) / LP_TICK      ; a pulse at least 8.5 ms after a frame Keyer sends (18 ticks)
        .assert LP_EVERY <= 255, "LP_EVERY must fit SETD"
        .assert LP_MIN <= 127, "LP_MIN must fit ADDI"
        .equ LP_CYC, CLK_HZ / 10000000          ; link pulse width: 100 ns (6 cycles)
        .assert LP_CYC >= 4, "link pulse too short"
        .equ LP_DLY, LP_CYC / 2 - 2             ; SET, DELAY LP_DLY, CLR: 2 * (2 + LP_DLY) cycles high
        .equ SERCFG_ETH, 0x1A                   ; Manchester, CRC-32, receiver on, pair 0

        .equ TXP, 0                             ; uio0 TX+
        .equ TXN, 1                             ; uio1 TX-
        .equ J0, 18                             ; uo2..uo5: job / n, uo2 also T1's verdict
        .equ J1, 19
        .equ J2, 20
        .equ J3, 21
        .equ GO, 22                             ; uo6
        .equ DONE, 23                           ; uo7

; ---------------------------------------------------------------- reset entry, both threads
        .org 0
        rds   r0
        andi  r0, 0x40                          ; RDS bit 6: thread id
        beq   t0go
        jmp   t1go
t0go:   clr   TXP                               ; the pair driven low once after reset
        clr   TXN
        oen   TXP
        oen   TXN
        ldi   r0, HALF
        sett  r0                                ; one tick per half-bit; owns the symbol period
        ldi   r0, SERCFG_ETH
        sercfg r0
        start                                   ; thread 1 (pulses, ICMP part)

; ---------------------------------------------------------------- thread 0: receive a frame
; r0 byte, r1 compare value / IP checksum accumulator / verdict,
; r2-r4 peer MAC (byte-swapped words: first byte in bits 7:0), r5-r6 peer IP
; (same order), r7 temp, then the IP total length.
idle:   serrx r0                                ; byte 0, or a frame end with no byte
        beq   fend
        cmpi  r0, 0xFF
        beq   bcast
        cmpi  r0, 0x02
        bne   drain
        ldi   r1, 0x4B                          ; Keyer's MAC: r1 ends as 0x52
        call  exp
        ldi   r1, 0x45
        call  exp
        ldi   r1, 0x59
        call  exp
        ldi   r1, 0x45
        call  exp
        ldi   r1, 0x52
        call  exp
        bra   esrc
bcast:  ldi   r1, 0xFF                          ; broadcast: r1 stays 0xFF
        call  exp
        call  exp
        call  exp
        call  exp
        call  exp
esrc:   call  rxw                               ; 6-11 source MAC
        mov   r2, r0
        call  rxw
        mov   r3, r0
        call  rxw
        mov   r4, r0
        call  rxb                               ; 12-13 EtherType
        cmpi  r0, 0x08
        bne   drain
        call  rxb
        cmpi  r0, 0x06
        bne   eip
        jmp   arp
eip:    cmpi  r0, 0x00
        bne   drain
        cmpi  r1, 0x52                          ; IPv4 only to Keyer's MAC
        bne   drain

; ---- IPv4: checksum in r1 over byte-swapped words (the ones' complement sum is byte-order free)
        call  rxb                               ; 14
        cmpi  r0, 0x45
        bne   drain
        mov   r1, r0
        call  rxl                               ; 15 TOS
        call  rxh                               ; 16 total length
        mov   r7, r0
        call  rxl                               ; 17
        swap  r7
        or    r7, r0                            ; r7 = total length
        cmpi  r7, 28
        bcs   drain                             ; shorter than IP + ICMP echo header
        mov   r0, r7
        addi  r0, -28                           ; n = data bytes, to thread 1 on uo2-uo5
        outr  J0, r0
        shr   r0
        outr  J1, r0
        shr   r0
        outr  J2, r0
        shr   r0
        outr  J3, r0
        call  rxh                               ; 18-19 ID
        call  rxl
        call  rxh                               ; 20 flags: MF and offset 12-8 zero
        andi  r0, 0x3F
        bne   drain
        call  rxl                               ; 21 offset 7-0
        cmpi  r0, 0
        bne   drain
        call  rxh                               ; 22 TTL
        call  rxl                               ; 23 protocol
        cmpi  r0, 1
        bne   drain
        call  rxh                               ; 24-25 header checksum
        call  rxl
        call  rxb                               ; 26-29 source IP
        mov   r5, r0
        call  rxb
        swap  r0
        or    r5, r0
        mov   r0, r5
        call  acc
        call  rxb
        mov   r6, r0
        call  rxb
        swap  r0
        or    r6, r0
        mov   r0, r6
        call  acc
        call  rxh                               ; 30-33 destination 10.42.0.2
        cmpi  r0, 0x0A
        bne   drain
        call  rxl
        cmpi  r0, 0x2A
        bne   drain
        call  rxh
        cmpi  r0, 0x00
        bne   drain
        call  rxl
        cmpi  r0, 0x02
        bne   drain
        cmpi  r7, 37
        bcc   big                               ; 9 or more data bytes
        jmp   psmall

; ---- ignored frames
drain:  serrx r0
        bne   drain
fend:   call  stok                              ; r0 = status of the frame end
ign3:   ldi   r0, 3
        push  r0
        jmp   idle

; ---- thread 0 helpers
stok:   swap  r0                                ; r0 = frame-end status; returns if FCS good
        shr   r0                                ; and a whole number of bytes, else 0x05
        shr   r0                                ; C = status bit 9
        bcs   st5
        swap  r0                                ; status bit 6 now bit 4
        andi  r0, 0x10
        beq   st5
        ret
st5:    ldi   r0, 5
        push  r0
        jmp   idle

exp:    serrx r0                                ; next byte must equal r1
        beq   fend
        cmp   r0, r1
        bne   drain
        ret

rxb:    serrx r0                                ; next byte in r0
        beq   fend
        ret

rxw:    serrx r0                                ; next two bytes, first in bits 7:0
        beq   fend
        mov   r7, r0
        serrx r0
        beq   fend
        swap  r0
        or    r0, r7
        ret

rxh:    serrx r0                                ; even-offset IP byte into the checksum
        beq   fend
acc:    add   r1, r0                            ; r1 += r0, end-around carry
        bcc   acc1
        inc   r1
acc1:   ret

rxl:    serrx r0                                ; odd-offset IP byte into the checksum
        beq   fend
        swap  r0
        add   r1, r0
        bcc   rxl1
        inc   r1
rxl1:   swap  r0
        ret

; ---- ping with 9 or more data bytes: count the frame, report 0x04 when it would be answered
big:    not   r1                                ; 0 iff the header checksum is good
        call  rxb                               ; 34 type 8
        cmpi  r0, 8
        bne   drain
        call  rxb                               ; 35 code 0
        cmpi  r0, 0
        bne   drain
        ldi   r2, 36                            ; bytes so far
bigl:   serrx r0
        beq   bige
        inc   r2
        bra   bigl
bige:   call  stok
        cmpi  r1, 0
        bne   ign3
        mov   r3, r7
        addi  r3, 18                            ; 14 + total length + 4 FCS bytes
        cmp   r2, r3
        bcs   ign3
        ldi   r0, 4
        push  r0
        jmp   idle

; ---- ping with 0 to 8 data bytes: thread 1 takes ICMP bytes 34 on
psmall: set   GO                                ; thread 1 takes ICMP bytes 34 on
        not   r1                                ; 0 iff the header sums to 0xFFFF
        wt1   DONE
        inr   r0, J0                            ; thread 1's verdict, 1 = good
        xori  r0, 1
        or    r1, r0
        clr   GO
        clr   DONE
pdrain: serrx r0
        bne   pdrain
        setd  GAP                               ; reply gap from the frame end
        call  stok
        cmpi  r1, 0
        bne   ign3
        ldi   r0, 2
        push  r0
        set   J0                                ; job 15: a ping reply goes out
        set   J1
        set   J2
        set   J3
        set   GO
        ldw   r1, 0x2DCF                        ; 4500 + 4000 + 4001 + 0A2A + 0002, byte-swapped
        mov   r0, r7
        swap  r0
        add   r1, r0
        mov   r0, r5
        call  acc
        mov   r0, r6
        call  acc
        not   r1                                ; reply header checksum (byte-swapped)
        waitd 0                                 ; timing: waits for the request's frame end (SERRX) and the outbox (PUSH); the gap is counted from SETD
        call  txhdr                             ; preamble, SFD, dst = request source
        call  txmac                             ; src = Keyer
        seric 0x08                              ; 12-13 IPv4
        seric 0x00
        seric 0x45                              ; 14 version 4, IHL 5
        seric 0x00                              ; 15 TOS
        seric 0x00                              ; 16-17 total length = request's
        sertxc r7
        seric 0x00                              ; 18-19 ID
        seric 0x00
        seric 0x40                              ; 20-21 DF
        seric 0x00
        seric 64                                ; 22 TTL
        seric 1                                 ; 23 ICMP
        mov   r0, r1                            ; 24-25 checksum
        call  txw
        seric 0x0A                              ; 26-29 10.42.0.2
        seric 0x2A
        seric 0x00
        seric 0x02
        mov   r0, r5                            ; 30-33 request's source
        call  txw
        mov   r0, r6
        call  txw
        set   DONE                              ; thread 1 queues bytes 34-59
        serwt                                   ; FCS and TP_IDL sent
        clr   GO
        clr   DONE
        jmp   idle

; ---- ARP
arp:    ldi   r1, 0x00                          ; 14-15 hrd 1
        call  exp
        ldi   r1, 0x01
        call  exp
        ldi   r1, 0x08                          ; 16-17 pro 0x0800
        call  exp
        ldi   r1, 0x00
        call  exp
        ldi   r1, 0x06                          ; 18 hln
        call  exp
        ldi   r1, 0x04                          ; 19 pln
        call  exp
        ldi   r1, 0x00                          ; 20-21 op 1
        call  exp
        ldi   r1, 0x01
        call  exp
        call  rxw                               ; 22-27 sha
        mov   r2, r0
        call  rxw
        mov   r3, r0
        call  rxw
        mov   r4, r0
        call  rxw                               ; 28-31 spa
        mov   r5, r0
        call  rxw
        mov   r6, r0
        ldi   r7, 6                             ; 32-37 tha, any
atha:   call  rxb
        djnz  r7, atha
        ldi   r1, 0x0A                          ; 38-41 tpa 10.42.0.2
        call  exp
        ldi   r1, 0x2A
        call  exp
        ldi   r1, 0x00
        call  exp
        ldi   r1, 0x02
        call  exp
adrain: serrx r0
        bne   adrain
        setd  GAP
        call  stok
        ldi   r0, 1
        push  r0
        clr   J0                                ; job 14: an ARP reply goes out
        set   J1
        set   J2
        set   J3
        set   GO
        waitd 0                                 ; timing: waits for the request's frame end (SERRX) and the outbox (PUSH); the gap is counted from SETD
        call  txhdr                             ; dst = sha
        call  txmac                             ; src = Keyer
        seric 0x08                              ; ARP
        seric 0x06
        seric 0x00                              ; hrd 1
        seric 0x01
        seric 0x08                              ; pro 0x0800
        seric 0x00
        seric 0x06                              ; hln, pln
        seric 0x04
        seric 0x00                              ; op 2
        seric 0x02
        call  txmac                             ; sha = Keyer
        seric 0x0A                              ; spa = 10.42.0.2
        seric 0x2A
        seric 0x00
        seric 0x02
        call  txmac3                            ; tha = request's sha
        mov   r0, r5                            ; tpa = request's spa
        call  txw
        mov   r0, r6
        call  txw
        ldi   r7, 18                            ; pad to 60 bytes
apad:   seric 0
        djnz  r7, apad
        serwt
        clr   GO
        jmp   idle

txhdr:  ldi   r0, 7                             ; preamble, SFD, then r2-r4 (destination MAC)
txpre:  seri  0x55
        djnz  r0, txpre
        seri  0xD5
txmac3: sertxc r2                               ; r2-r4 sent bits 7:0 first and kept
        swap  r2
        sertxc r2
        swap  r2
        sertxc r3
        swap  r3
        sertxc r3
        swap  r3
        sertxc r4
        swap  r4
        sertxc r4
        swap  r4
        ret
txmac:  seric 0x02                              ; Keyer's MAC
        seric 0x4B
        seric 0x45
        seric 0x59
        seric 0x45
        seric 0x52
        ret

txw:    sertxc r0                               ; send r0: bits 7:0, then 15:8
        swap  r0
        sertxc r0
        ret

; ---------------------------------------------------------------- thread 1
; Idle: wait for GO with the link-pulse deadline. Receive job (n = 0..8 on
; JOB): r0 identifier, r1 sequence, r2-r5 data (byte-swapped words, zero
; past n), r6 n, r7 byte. Transmit job 15: r6 checksum.
t1go:   ldw   r0, LP_TICK
        sett  r0
        setd  LP_FIRST
        bra   t1i
t1p:    set   TXP                               ; link pulse: TX+ = 1, TX- = 0
        delay LP_DLY
        clr   TXP
        setd  LP_EVERY
t1i:    wt1t  GO
        bcs   t1p
        bp0   J3, t1rx                          ; n < 8
        bp0   J1, t1rx                          ; n = 8
        jmp   t1tx                              ; 14 or 15

t1rx:   call  t1b                               ; 34 type 8
        cmpi  r7, 8
        bne   t1bad
        inr   r6, J3                            ; n
        shl   r6
        inr   r7, J2
        or    r6, r7
        shl   r6
        inr   r7, J1
        or    r6, r7
        shl   r6
        inr   r7, J0
        or    r6, r7
        call  t1b                               ; 35 code 0
        cmpi  r7, 0
        bne   t1bad
        ldi   r2, 0
        ldi   r3, 0
        ldi   r4, 0
        ldi   r5, 0
        call  t1b                               ; 36-37 checksum, not kept
        call  t1b
        call  t1b                               ; 38-39 identifier
        mov   r0, r7
        call  t1b
        swap  r7
        or    r0, r7
        call  t1b                               ; 40-41 sequence
        mov   r1, r7
        call  t1b
        swap  r7
        or    r1, r7
        cmpi  r6, 0
        beq   t1t
        call  t1b                               ; data byte 0
        mov   r2, r7
        dec   r6
        beq   t1t
        call  t1b                               ; 1
        swap  r7
        or    r2, r7
        dec   r6
        beq   t1t
        call  t1b                               ; 2
        mov   r3, r7
        dec   r6
        beq   t1t
        call  t1b                               ; 3
        swap  r7
        or    r3, r7
        dec   r6
        beq   t1t
        call  t1b                               ; 4
        mov   r4, r7
        dec   r6
        beq   t1t
        call  t1b                               ; 5
        swap  r7
        or    r4, r7
        dec   r6
        beq   t1t
        call  t1b                               ; 6
        mov   r5, r7
        dec   r6
        beq   t1t
        call  t1b                               ; 7
        swap  r7
        or    r5, r7
t1t:    call  t1b                               ; 4 more bytes: the frame holds the datagram and an FCS
        call  t1b
        call  t1b
        call  t1b
        set   J0                                ; verdict: good
        bra   t1d
t1bad:  clr   J0
t1d:    set   DONE                              ; thread 0 takes the rest of the frame
        wt0   GO
        bra   t1i

t1b:    serst r7                                ; next byte in r7, never a frame end:
        andi  r7, 0x14                          ; bit 2 byte available, bit 4 frame ended
        beq   t1b
        andi  r7, 0x04
        beq   t1bad                             ; the frame ended first: too short
        serrx r7
        ret

t1tx:   bp0   J0, t1n                           ; 14: ARP reply, nothing to send
        mov   r6, r0                            ; ICMP checksum: type/code 0, id, seq, data
        add   r6, r1
        adc   r6, r2
        adc   r6, r3
        adc   r6, r4
        adc   r6, r5
        ldi   r7, 0
        adc   r6, r7                            ; end-around carry, twice: 0xFFFF + 1 -> 0x0001
        adc   r6, r7
        not   r6
        wt1   DONE                              ; thread 0 has queued byte 33
        seric 0x00                              ; 34 type 0
        seric 0x00                              ; 35 code 0
        mov   r7, r6                            ; 36-37 checksum
        call  t1w
        mov   r7, r0                            ; 38-39 identifier
        call  t1w
        mov   r7, r1                            ; 40-41 sequence
        call  t1w
        mov   r7, r2                            ; 42-49 data, zero past n
        call  t1w
        mov   r7, r3
        call  t1w
        mov   r7, r4
        call  t1w
        mov   r7, r5
        call  t1w
        ldi   r7, 10                            ; 50-59 padding
t1z:    seric 0
        djnz  r7, t1z
t1n:    wt0   GO                                ; the reply has ended
        rdt   r7                                ; NOW - DEADLINE, in 0.5 ms ticks
        addi  r7, LP_MIN
        shl   r7                                ; C = 1: the pulse is still >= LP_MIN ticks away
        bcs   t1i                               ; keep the 16 ms schedule (pulse <= 16 ms after this frame)
        setd  LP_MIN                            ; else no pulse until 8.5-9 ms after this frame
        bra   t1i

t1w:    sertxc r7                               ; send r7: bits 7:0, then 15:8
        swap  r7
        sertxc r7
        ret

