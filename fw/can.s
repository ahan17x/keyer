; CAN 2.0A node: data frames with 11-bit identifiers and 0 to 8 data
; bytes, with bit stuffing, CRC-15, ACK, bitwise arbitration, automatic
; retransmission and the active error flag. One core is one node: thread 0
; is the bit engine, thread 1 holds the frame to send. docs/FACTS.md O20
; to O28 hold the rules used here.
;
; Host protocol
;   Send (thread 1): INBOX1 <- 12 bytes, the frame's bits from SOF to the
;     last data bit (SOF, ID-10 .. ID-0, RTR, IDE, r0, DLC, data) MSB first,
;     zero-padded: tools/can_host.py pack_frame(). No stuffing and no CRC:
;     the engine adds both. OUTBOX1 gets 0x01 when the frame was sent and
;     acknowledged, and 0x02 each time it must be sent again (arbitration
;     lost, no ACK, an error); the retry is automatic.
;   Receive (thread 0): for every frame on the bus, this node's own
;     included, OUTBOX0 gets the destuffed bits after SOF, eight to a byte,
;     MSB first, from ID-10 to the last CRC bit, padded with seven 0 bits
;     (5 + min(DLC, 8) bytes), then two status bytes: the CRC register
;     after the last CRC bit, low byte first (0, 0 = CRC good). Bit 0 of the
;     first status byte set means a stuff, form, bit or ACK error; the
;     record was then padded with 0 bits to the length its DLC field gives.
;     tools/can_host.py parse_records() reads them.
;   Start: load, set PC1 = feed, run both threads. Nodes that are to
;     arbitrate are started on the same cycle (D-062's synchronized start)
;     with their frames already in their inboxes; each first waits for 11
;     recessive bits (bus integration), so both send the SOF together.
;
; Timing. The timer ticks every CAN_DIV cycles; a bit is CAN_BIT ticks and
; the sample point is CAN_SP ticks into the bit (7/8, FACTS O28). The
; longest path from a bit start to its sample point is measured by
; tools/test_fw_can.py; 250 kbit/s is the fastest standard rate (FACTS O28)
; that fits at both 50 and 60 MHz. DECISIONS D-064.
; The engine hard-synchronises on the SOF edge seen while the bus is idle
; and does not resynchronise inside a frame (FACTS O27): enough between the
; cores of one chip and between nodes whose clocks agree to well under
; 12.5% / 130 bits (0.1%).
; Not implemented: remote frames (the RTR bit is sent as packed and only
; recorded), overload frames, error frames for CRC errors (the receiver
; withholds the ACK instead), error counters and bus-off.
;
; Pins: CAN the bus (open-drain), and five uo pins private to this core
; through which the threads talk (uo levels read back with no delay):
;   NB    thread 1 -> 0: the frame bit offered next
;   TXREQ thread 1 -> 0: a frame is ready
;   ADV   thread 0 -> 1: pulse = NB was taken (or see DONE, REW)
;   REW   thread 0 -> 1: with ADV, rewind the frame for a retry
;   DONE  thread 0 -> 1: with ADV, the frame was sent and acknowledged
;
; Engine registers: r0 receive shift (a sentinel bit marks the fill), r1
; CRC (CRC_RG(14:0) in bits 15:1), r2 the last bits on the bus, newest in
; bit 0 (five equal ones mean a stuff bit is next), r3 1 after a stuff bit,
; 0 after a data bit, r4 index of the next destuffed bit (SOF = 0), r5 the
; header bits, then from index 19 the index of the CRC delimiter
; (34 + 8 * min(DLC, 8)), r6 the bit being sent (0, 1, or 3 for the CRC
; delimiter) or RX while receiving, r7 the bus bit or the next bit to send.

.equ CLK_HZ, 60000000   ; default the hardened clock (D-066); keyerasm -D sets another (D-063)
.equ CAN_BPS, 250000
.equ CAN_DIV, 2
.equ CAN_BIT, CLK_HZ / CAN_DIV / CAN_BPS
.equ CAN_SP, (CAN_BIT * 7 + 4) / 8
.equ CAN_PS2, CAN_BIT - CAN_SP

.equ CAN, uio0
.equ NB, uo2
.equ TXREQ, uo3
.equ ADV, uo4
.equ REW, uo5
.equ DONE, uo6

.equ RX, 0x81                   ; r6 while receiving (bit 0 = recessive)

; ================================================================ engine (thread 0)
eng:    od    CAN
        jmp   e_int             ; bus integration, then idle

; ---------------------------------------------------------------- receive
rx_sof: bp1   TXREQ, tx_go      ; a frame waiting: join the arbitration (sending the SOF too)
        call  init              ; hard synchronisation on the SOF edge
rx_bit: waitd CAN_SP
        inr   r7, CAN
        waitd CAN_PS2
        call  proc
        bne   rx_bit
        mov   r7, r2            ; after the last CRC bit: a stuff bit first?
        andi  r7, 31
        beq   rx_bit
        cmpi  r7, 31
        beq   rx_bit
        jmp   tail

idle:   bp0   CAN, rx_sof
        bp0   TXREQ, idle

; ---------------------------------------------------------------- transmit
tx_go:  call  init
        clr   REW
        clr   DONE
        inr   r6, NB            ; SOF
        sett  r7                ; the bit grid from the SOF edge (r7 = CAN_DIV from init)
        outr  CAN, r6
        call  adv
tx_bit: mov   r7, r6            ; account for the bit on the pin as if the bus shows it
        call  proc
        mov   r7, r2
        andi  r7, 31
        beq   tx_n1             ; five 0s: a stuff 1
        xori  r7, 31
        beq   tx_smp            ; five 1s: a stuff 0
        cmpi  r4, 19
        bcs   tx_feed
        ldi   r7, 3
        cmp   r4, r5
        beq   tx_smp            ; the CRC delimiter
        mov   r7, r5
        addi  r7, -15
        cmp   r4, r7
        bcs   tx_feed           ; data
        mov   r7, r1            ; CRC: CRC_RG(14), shifted along by proc
        shl   r7
        ldi   r7, 0
        rcl   r7
        bra   tx_smp
tx_n1:  ldi   r7, 1
        bra   tx_smp
tx_feed:
        inr   r7, NB
        call  adv
tx_smp: cmpi  r6, 0
        waitd CAN_SP
        beq   tx_s0
        bp0   CAN, tx_lost      ; sent recessive, the bus is dominant
        bra   tx_ok
tx_s0:  bp1   CAN, t_err        ; sent dominant, the bus is recessive: bit error
tx_ok:  waitd CAN_PS2
        mov   r6, r7
        outr  CAN, r6
        cmpi  r6, 3
        bne   tx_bit
        jmp   tail

; Sent 1, read 0. Arbitration is lost if that was a data bit up to RTR
; (index 12, so r4 is at most 13 now; SOF is sent dominant, so it cannot
; be index 0); otherwise it is a bit error. Undo the 1 that proc took, take
; the 0, and go on as a receiver.
tx_lost:
        cmpi  r3, 0
        bne   err               ; a stuff bit
        cmpi  r4, 14
        bcc   err
        waitd CAN_PS2           ; the bit ends; the rest fits before the next sample point
        set   REW               ; the feeder rewinds and holds TXREQ low meanwhile
        call  adv
        ldi   r6, RX
        xori  r2, 1             ; the bit history
        swap  r1                ; the CRC after a 0: one XOR of the polynomial away
        xori  r1, 0x8B
        swap  r1
        xori  r1, 0x32
        xori  r0, 1             ; the recorded bit
        xori  r5, 1             ; the header bit
        jmp   rx_bit

; ---------------------------------------------------------------- tail
; Entered just after the start of the CRC delimiter, pin released.
t_err:  jmp   err
tail:   waitd CAN_SP
        bp0   CAN, t_err        ; form error
        ldi   r7, 1
        cmpi  r6, RX
        bne   t_ack             ; a transmitter leaves the ACK slot recessive
        cmpi  r1, 0
        bne   t_ack             ; CRC bad: no ACK
        ldi   r7, 0
t_ack:  waitd CAN_PS2
        outr  CAN, r7           ; ACK slot
        waitd CAN_SP
        cmpi  r6, RX
        beq   t_acd
        bp1   CAN, t_err        ; a transmitter: nobody acknowledged
t_acd:  waitd CAN_PS2
        set   CAN               ; ACK delimiter
        call  flush
        ldi   r4, 0             ; the record is complete
        ldi   r7, 11            ; ACK delimiter, EOF, intermission
        bra   t_e1
t_el:   waitd CAN_PS2
t_e1:   waitd CAN_SP
        bp0   CAN, t_err
        djnz  r7, t_el
        cmpi  r6, RX
        beq   t_idle
        set   DONE              ; sent: the feeder reports it and takes the next frame
        call  adv
        wt0   TXREQ
t_idle: setd  CAN_PS2           ; to the end of the intermission, catching a SOF edge
        wt0t  CAN               ; at once (without this a late grid grows frame by frame)
        bcc   rx_sof
        jmp   idle

; ---------------------------------------------------------------- errors
; e_next: a stuff error, found while processing the bit after the bit end:
; the flag starts one bit later, at the end of the bit now on the bus.
e_next: waitd CAN_SP
; Entered between a sample point and the end of the bit that showed the
; error; the active error flag (six dominant bits) starts with the next bit
; (FACTS O26). Then the bus must be recessive for 11 bits, counted from
; the flag's end. The record is padded and flushed while the flag is on the
; bus, and the deadlines of the six WAITDs absorb that time, so the count
; starts where the flag ends. (Padded after the flag, the count started 2.7
; bits late and missed the other node's retransmission: docs/outside_cores.md,
; B14.) A pad longer than the flag lengthens it instead; every node still
; counts from the same recessive edge. The pad calls p_rec past its SOF
; test, to keep the longest flag (an error just after DLC = 8 is seen)
; within the 13 dominant bits a node tolerates after starting its own.
err:    waitd CAN_PS2
        clr   CAN               ; the flag
        cmpi  r6, RX
        beq   e_rec
        set   REW               ; a transmitter: rewind for the retry
        call  adv
e_rec:  cmpi  r4, 0
        beq   e_flag            ; nothing recorded, or the record is complete
        cmpi  r4, 19
        bcs   e_pad
        cmp   r4, r5
        beq   e_fl
e_pad:  ldi   r7, 0             ; pad the record with 0 bits to its full length
        call  p_r1
        bne   e_pad             ; bound 97 (to r5 <= 34 + 64 = 98, from r4 >= 1)
e_fl:   ori   r1, 1             ; the error mark
        call  flush
e_flag: ldi   r7, 6
e_six:  waitd CAN_BIT           ; timing: late by design when the pad outlasts the flag: longest 10.4 bits at 60 MHz, 12.5 at 50 (test_fw_can), under the 6 + 7 a node tolerates (FACTS_PROTOCOLS OC11)
        djnz  r7, e_six
        set   CAN
e_int:  call  init
        ldi   r7, 11
        bra   e_sp
e_i0:   ldi   r7, 11
e_i:    waitd CAN_PS2
e_sp:   waitd CAN_SP
        bp0   CAN, e_i0
        djnz  r7, e_i
        jmp   t_idle            ; the last bit's end, catching a SOF edge on the way

; ---------------------------------------------------------------- subroutines
; init: bit grid from now, receive state cleared.
init:   ldi   r7, CAN_DIV
        sett  r7
        ldi   r0, 0x80          ; sentinel: C comes out on the ninth bit
        ldi   r1, 0
        ldi   r2, 21            ; 10101: no run yet
        ldi   r4, 0
        ldi   r6, RX
        ret

; flush: push the last recorded bit padded with seven 0 bits (at the end of
; a record, 33 + 8n bits, r0 holds exactly that bit), then the CRC register.
flush:  shr   r0
        ldi   r0, 0
        rcr   r0
        swap  r0
        pushnb r0
        pushnb r1
        swap  r1
        pushnb r1
        ret

adv:    set   ADV
        clr   ADV
        ret

; proc: account for one bus bit, r7 = 0 or 1 (r7 is consumed). A stuff
; bit only restarts the history (and a sixth equal bit is a stuff error).
; A data bit also goes into the CRC, the record (pushed one bit late, so a
; lost arbitration can still correct it) and the header, and is counted.
; Returns Z = 1 when the last CRC bit has been taken (r4 = r5).
proc:   mov   r3, r2
        andi  r3, 31
        beq   p_st
        cmpi  r3, 31
        beq   p_st
        shr   r7
        rcr   r7                ; r7 = bit << 15
        mov   r3, r7
        shl   r3                ; C = bit, r3 = 0: a data bit
        rcl   r2
        xor   r1, r7            ; C = CRC_RG(14) ^ bit after the shift
        shl   r1
        bcc   p_rec
        swap  r1                ; CRC_RG ^= 0x4599, in bits 15:1
        xori  r1, 0x8B
        swap  r1
        xori  r1, 0x32
p_rec:  cmpi  r4, 0
        beq   p_inc             ; SOF is not recorded
p_r1:   shl   r7                ; (entered here by the error pad, r4 >= 1)
        rcl   r0
        bcc   p_h
        mov   r7, r0            ; r0[8:1] is the previous eight bits
        shr   r7
        pushnb r7
        andi  r0, 1
        ldih  r0, 1
p_h:    cmpi  r4, 19
        bcc   p_inc
        mov   r7, r0
        shr   r7
        rcl   r5
p_inc:  inc   r4
        cmpi  r4, 19
        bcs   p_ret
        bne   p_cmp
        andi  r5, 15            ; index 19: r5 = 34 + 8 * min(DLC, 8)
        cmpi  r5, 9
        bcs   p_dlc
        ldi   r5, 8
p_dlc:  shl   r5
        shl   r5
        shl   r5
        addi  r5, 34
p_cmp:  cmp   r4, r5
p_ret:  ret
p_st:   xor   r3, r7            ; a stuff bit must differ from the five before
        andi  r3, 1
        beq   e_next            ; stuff error (reached from rx_bit only: LR is dropped)
        ldi   r2, 2             ; history: the stuff bit after its complement
        sub   r2, r7
        cmpi  r4, 34
        bcs   p_ret
        bra   p_cmp

; ================================================================ feeder (thread 1)
; The frame waits in r0..r5 as 96 bits, first bit at r0[15]; NB shows it.
; Each ADV pulse rotates the 96 bits left by one (r6 counts them), so a
; rewind is rotating on to 96.
feed:   ldi   r6, 12
f_byte: pop   r7
        swap  r7
        ori   r7, 0x80          ; sentinel
f_bit:  shl   r7
        beq   f_next
        call  sh
        bra   f_bit
f_next: djnz  r6, f_byte
f_rdy:  set   TXREQ
f_show: mov   r7, r0
        shl   r7
        wrc   NB
        wtr   ADV
        bp1   DONE, f_done
        bp1   REW, f_rew
        call  rot
        bra   f_show
f_rew:  clr   TXREQ
f_rl:   call  rot
        cmpi  r6, 96
        bne   f_rl
        ldi   r6, 0
        ldi   r7, 2
        pushnb r7
        bra   f_rdy
f_done: clr   TXREQ
        ldi   r7, 1
        pushnb r7
        bra   feed

; rot: rotate the frame left by one bit and count it. sh: shift C in at
; r5[0]; C = the bit that leaves r0[15].
rot:    inc   r6
        mov   r7, r0
        shl   r7
sh:     rcl   r5
        rcl   r4
        rcl   r3
        rcl   r2
        rcl   r1
        rcl   r0
        ret
