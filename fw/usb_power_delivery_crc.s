; usb_power_delivery_crc.s -- USB Power Delivery SOP port on the CC wire
; (task 17), on stage 3a's CRC unit (SEMANTICS 15.10, D-093): the same
; port as usb_power_delivery.s, word for word, except that the CRC-32 is
; computed by the tile's CRC unit (CRCB a byte) instead of a 15-word
; subroutine that took 8 loop passes a byte. Tile 0 only (a tile with 512
; words, SEMANTICS 19); it is outside SEMANTICS 17's lineage (constraint 8).
; The unit's polynomial is set once at start (init); the register is set to
; FFFFFFFF before each CRC and read back with CRCRL / CRCRH.
;
;
; What it does. Thread 0 takes whole PD messages from its inbox and sends
; each as one BMC frame on CC: preamble (64 bits 0,1,...), SOP (Sync-1 x3,
; Sync-2), the message bytes and their CRC-32 as 4b5b symbols (low nibble
; first), EOP, then a trailing edge one bit time after the start of EOP's
; last bit. It then listens on CC for the partner's GoodCRC, decodes it
; (BMC by edge intervals, rule "over 2.5 us is a 0"), checks SOP, header
; type 00001, NDO 0, bit 15 = 0, MessageID equal to ours, the CRC-32 and
; the EOP, and pushes one status byte: 0x00 as soon as a good GoodCRC has
; been decoded (then waits for the wire to be high and 28 to 32 us more
; before the next frame), else 0x01 at 1.0 ms after its own trailing edge (silent
; partner, wrong or broken frame). No retries.
;
; Pins. CC = uio4: driven by the serializer in NRZI mode on pin pair 2
; (P = uio4, N = uio5) only from the first edge of a frame to the end of
; its tail, released (input, pull-up high) at all other times. uio5 is the
; pair's N pin and is driven during the frame (not judged). No other pin.
;
; Bit level. The serializer runs at one tick per half bit
; (HALF = CLK_HZ / 600000 cycles: 100 at 60 MHz, 83 at 50 MHz = 301.2
; kbit/s). A BMC bit b is sent as two NRZI symbols: 0 (a transition at the
; cell start), then NOT b (a transition in the middle for a 1). The frame
; is coded from J (P low), so its first edge falls from idle. After EOP the
; firmware sends six raw symbols: a transition (the trailing edge), then
; the level held (trailing edge falling) or held one bit time and dropped
; (trailing edge rising); the engine's tail then holds P low for 3 more
; half bits and releases it. Low after the trailing edge: 15 us or 11.7
; us; release 9 half bits (15 us) after the trailing edge.
;
; Host interface (thread 0). Inbox: messages back to back, each the 16-bit
; header low byte first, then NDO (header bits 14:12) data objects of 4
; bytes, low byte first. Header bit 15 must be 0. Outbox: one byte per
; message, 0x00 acknowledged (GoodCRC with our MessageID and a good CRC),
; 0x01 not.
;
; Limits. SOP only; no Extended messages; no retries; one GoodCRC frame is
; examined per message (the first frame after ours); the receiver accepts
; partner rates whose half bit is under 2.5 us and whose bit is over it
; (270 to 330 kbit/s pass with margin). The GoodCRC's header bits 5, 6, 7
; and 8 are not checked (they are in its CRC). Clocks: 60 and 50 MHz are
; tested; the asserts below bound the others.
;
; Facts relied on (TASK.md): K17.1 frame layout, K17.2 preamble, K17.3
; 4b5b table, K17.4 SOP, K17.5 byte and nibble order, K17.6 CRC-32,
; K17.7 EOP, K17.8 BMC, K17.9 rate, K17.10/K17.11 edge grid and rate
; stability, K17.12 start, K17.13 end and release, K17.14 gap, K17.15
; tTransmit, K17.16 tReceive window, K17.17/K17.18 GoodCRC header,
; K17.20 retries left to the host, K17.21 decoder rules.

        .equ CLK_HZ, 60000000
        .equ CC, 4                      ; uio4
        .equ HALF, CLK_HZ / 600000      ; half bit, serializer symbol period (K17.9)
        .equ TICK, CLK_HZ / 250000      ; 4 us receive timer tick
        .equ TH, CLK_HZ / 400000        ; 2.5 us: a longer interval is a 0 (K17.21)
        .equ DL, 246                    ; 15 us tail + 246 x 4 us = 999 us (K17.16)
        .equ GAP, 8                     ; 8 ticks: 28 to 32 us before the next frame (K17.14)
        .equ SERCFG_V, 0x81             ; NRZI, no stuffing, receiver off, pair 2 (uio4/uio5)
        .equ SOPPAT, 0x8E31             ; the last 16 SOP bits, newest in bit 15 (K17.4)

        .assert 8 <= HALF <= 255, "CLK_HZ out of range for the half bit"
        .assert (TICK <= 255) & (TH <= 255), "CLK_HZ out of range for the receive timer"

; ---------------------------------------------------------------- transmit
; The CRC unit: polynomial EDB88320, the reflected form of 04C11DB7 (K17.6),
; for both directions; set once.
init:   ldw   r1, 0x8320
        crcpl r1
        ldw   r1, 0xEDB8
        crcph r1
; r0 serializer byte being built (sentinel 0x80), r2:r3 the CRC-32 once read
; back from the unit, r4 byte,
; r5 byte count, r6 = header high byte << 8 | XOR of the symbols sent
; (inverted, for the line level at EOP), r1 and r7 scratch.
msg:    pop   r4                        ; header low byte
        ldi   r1, HALF
        sett  r1
        ldi   r1, SERCFG_V
        sercfg r1
        ldi   r2, 0
        not   r2
        crcwl r2
        crcwh r2                        ; CRC = FFFFFFFF (K17.6)
        ldi   r6, 0
        ldi   r0, 0x80
        seri  0x23                      ; preamble bits 0..3 (first half bit from J)
        ldi   r1, 15
pre:    seri  0x22                      ; preamble, 4 bits a byte (K17.2)
        djnz  r1, pre
        ldi   r5, 3
sop:    ldi   r1, 0x18                  ; Sync-1 x 3
        call  ps
        djnz  r5, sop
        ldi   r1, 0x11                  ; Sync-2
        call  ps
        call  sb                        ; header byte 0
        crcb  r4
        pop   r4                        ; header byte 1
        call  sb
        mov   r7, r4
        swap  r7
        or    r6, r7                    ; keep it for the MessageID check
        mov   r5, r4
        shr   r5
        shr   r5
        andi  r5, 0x1C                  ; 4 * NDO
        crcb  r4
        cmpi  r5, 0
        beq   crco
db:     pop   r4                        ; data object bytes
        call  sb
        crcb  r4
        djnz  r5, db
crco:   crcrl r2
        crcrh r3
        not   r2                        ; send ~CRC, low byte first
        not   r3
        ldi   r5, 2
cb:     mov   r4, r2
        call  sb
        swap  r4
        call  sb
        mov   r2, r3
        djnz  r5, cb
        ldi   r1, 0x0D                  ; EOP (K17.7)
        call  ps
        ; trailing edge and tail (K17.13). The line is high after the
        ; preamble; each symbol toggles it parity(~code) times.
        mov   r1, r6
        ldi   r7, 0xF8                  ; level high: 0,1,1,1,1,1 (falls, stays low)
        ldi   r5, 5
par:    shr   r1
        bcc   parn
        xori  r7, 0x10                  ; level low: 0,1,0,1,1,1 (rises, a bit high, falls)
parn:   djnz  r5, par
        ldi   r1, 6
tsh:    shr   r0
        djnz  r1, tsh
        swap  r0
        or    r0, r7
        sertx r0
        serwt                           ; the engine's tail: 3 half bits low, release

; ---------------------------------------------------------------- receive
; r0 time of the last edge (CYC), r1 scratch, r2 half-bit state,
; r3 low byte = our header high byte, r4 r7 r6 r5 the received bits.
        ldi   r1, TICK
        sett  r1
        setd  DL                        ; deadline: 1.0 ms after our trailing edge
        mov   r3, r6
        swap  r3
        wt1t  CC
        wt0t  CC                        ; the partner's first edge
        rdcyc r0
        bcs   fail
        ldi   r2, 0
hunt:   call  getbit                    ; preamble, then the SOP
        rcr   r4
        ldw   r1, SOPPAT
        cmp   r4, r1
        bne   hunt                      ; bound 100
        ldi   r4, 0x80
        swap  r4                        ; sentinel: 64 bits
        ldi   r5, 0
        ldi   r6, 0
        ldi   r7, 0
st:     call  getbit                    ; 12 symbols and EOP's first 4 bits
        rcr   r4
        rcr   r7
        rcr   r6
        rcr   r5
        bcc   st                        ; bound 64
        call  getbit                    ; EOP's last bit (a 0), ended by the trailing edge
        bcs   fail
        ; check: the chain holds bit i at index i (r5 = 0..15, r6, r7, r4)
        call  getsym
        cmpi  r0, 0x09                  ; nibble 0 = 1 (type 00001 low bits)
        bne   fail
        call  getsym
        ldi   r2, 16
s1:     addi  r2, -2                    ; nibble 1, even (type bit 4 = 0)
        bcc   fail
        mov   r1, r2
        call  enc
        cmp   r1, r0
        bne   s1                        ; bound 8
        shl   r2
        shl   r2
        shl   r2
        shl   r2
        ori   r2, 1
        swap  r2
        andi  r3, 0xFF
        or    r3, r2                    ; r3 = header byte 0 << 8 | our header byte 1
        call  getsym
        ldi   r2, 16
s2:     addi  r2, -1                    ; nibble 2
        bcc   fail
        mov   r1, r2
        call  enc
        cmp   r1, r0
        bne   s2                        ; bound 16
        mov   r1, r3
        xor   r1, r2
        andi  r1, 0x0E                  ; MessageID (K17.17)
        bne   fail
        call  getsym
        cmpi  r0, 0x1E                  ; nibble 3 = 0: NDO 0, bit 15 = 0
        bne   fail
        ldi   r0, 0                     ; r2 = header byte 1, r3 bits 15:8 = header byte 0
        not   r0
        crcwl r0
        crcwh r0                        ; CRC = FFFFFFFF
        mov   r1, r3
        swap  r1
        crcb  r1                        ; header byte 0 (CRCB takes bits 7:0)
        crcb  r2                        ; header byte 1
        crcrl r2                        ; r4 is still 0 here: the chain's last
        crcrh r3                        ; bits have moved down into r7..r5
        not   r2
        not   r3
cl:     call  getsym                    ; CRC symbols against the CRC
        mov   r1, r2
        call  enc
        cmp   r1, r0
        bne   fail
        ldi   r1, 4
c4:     shr   r3
        rcr   r2
        djnz  r1, c4
        mov   r1, r6
        or    r1, r7
        bne   cl                        ; bound 9
        cmpi  r5, 0x0D                  ; EOP bits 1,0,1,1 left alone
        bne   cl                        ; bound 9
        ldi   r1, 0
        push  r1                        ; acknowledged
        wt1t  CC                        ; the partner has released the wire
        setd  GAP
        waitd 0                         ; then 28 to 32 us (K17.14)
        jmp   msg
fail:   waitd 0                         ; timing: waits for the 1.0 ms report time by design (the receive loops before it wait on the partner)
        ldi   r1, 1
        push  r1
        jmp   msg

; getbit: C = the next BMC bit, at the edge that ends it. Uses r0 r1 r2.
getbit: ldi   r2, 0
gbl:    bp0   CC, gbr
        wt0t  CC
        rdcyc r1
        bra   gb2
gbr:    wt1t  CC
        rdcyc r1
gb2:    bcs   fail                      ; deadline
        sub   r1, r0
        add   r0, r1
        cmpi  r1, TH
        bcc   gbz
        xori  r2, 1                     ; a half bit
        bne   gbl                       ; bound 1
        ret                             ; C = 1 from the CMPI
gbz:    or    r2, r2                    ; a whole bit: C = 0 from the CMPI
        bne   fail                      ; after a lone half bit: broken
        ret

; sb: send byte r4 as two symbols, low nibble first (K17.5). Uses r1 r7.
sb:     rdlr  r7
        mov   r1, r4
        call  enc
        call  ps
        mov   r1, r4
        shr   r1
        shr   r1
        shr   r1
        shr   r1
        call  enc
        call  ps
        jmpr  r7

; ps: send the 5-bit symbol r1 (b0 first) as 5 BMC bits. Uses r0 r1 r6.
ps:     xori  r1, 0x3F                  ; NOT b, and a sentinel in bit 5
        xor   r6, r1
psl:    shr   r0
        shr   r1
        rcr   r0                        ; NRZI symbols 0, NOT b
        bcs   pse
psr:    cmpi  r1, 1
        bne   psl
        ret
pse:    swap  r0
        sertx r0
        ldi   r0, 0x80
        bra   psr

; enc: r1 = 4b5b code of nibble r1 & 15 (K17.3). Enters the chain at the
; nibble; the chain sums to chain + code, and chain is 32-aligned.
enc:    andi  r1, 15
        ori   r1, chain
        jmpr  r1

        .org  0xE0
chain:  addi  r1, 22
        addi  r1, -10
        addi  r1, 0
        addi  r1, 12
        addi  r1, 0
        addi  r1, -2
        addi  r1, 0
        addi  r1, -2
        addi  r1, 0
        addi  r1, -2
        addi  r1, 0
        addi  r1, -2
        addi  r1, 0
        addi  r1, 0
        addi  r1, 0
        addi  r1, 14
        andi  r1, 31
        ret

; getsym: r0 = the next 5-bit symbol from the chain (first bit = bit 0).
getsym: ldi   r0, 0x10
gs:     shr   r4
        rcr   r7
        rcr   r6
        rcr   r5
        rcr   r0
        bcc   gs                        ; bound 5
        swap  r0
        shr   r0
        shr   r0
        shr   r0
        ret
