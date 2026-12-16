; swim.s: STM8 SWIM target (the debug single-wire bus of ST UM0470).
;
; What it does. Keyer plays the STM8 that a SWIM host (ST-LINK) talks to.
; It waits for the SWIM entry sequence (rising edge to rising edge: four
; periods of 1 ms, then four of 0.5 ms; only that 2:1 ratio activates it),
; answers with a sync pulse of 128 T, then serves host commands:
;   SRST (000): ACK, nothing else;
;   WOTF (010): N, @E, @H, @L, then N host data frames, each ACKed;
;   ROTF (001): N, @E, @H, @L, then N target data frames carrying inbox bytes.
; Host frames ('0' header, 3 or 8 bits MSB first, parity) are ACKed ('1') if
; the parity is right, NACKed ('0') if not; the host then resends. A target
; data frame NACKed by the host is sent again with the same byte. A low longer
; than 64 T is a communication reset: the command is dropped, and once the
; line rises a sync is sent (after 4 us) and a new command awaited.
;
; Pin. uio4 (pin 4) only, open drain (OD 4), pulled up outside the chip: the
; firmware only pulls it low or releases it. Thread 0 only.
;
; Timing. T = 1/8 MHz = CLK_HZ / 8e6 cycles (7.5 at 60 MHz, 6.25 at 50, 2.5
; at 20). Every delay comes from CLK_HZ. The timer runs at 2 cycles per tick,
; one tick per slot, so every time below is a count of slots:
;   sync low 128 T exactly; '1' low 2 T, '0' low 20 T (18.4 T at 20 MHz,
;   where 20 T does not leave the loop time to get back), bit period 22 T
;   (rounded to the slot); host bits sampled about 8.5 T after their falling
;   edge; reset when the line stays low 64 T after a falling edge.
;   Ack and next data header: 28 T after the falling edge of the host's last
;   bit when that bit is '1', 14 T after its rising edge when it is '0' (so
;   30 to 34 T for a host '0' of 16 to 20 T); the first ROTF header 28 T after
;   our ack of @L. At 20 MHz the ROTF headers come later (about 35 to 47 T):
;   building the next frame takes longer than that budget; the bit grid is
;   restarted at the real start (SETD 0), so the frame's own timing holds.
;   Measured on keyersim at 60/50/20 MHz: '1' 2.13/1.92/2.40 T, '0'
;   20.00/19.84/18.40 T, bit period 22.13/22.08/22.40 T, sync 128.000 T
;   starting about 5 us after the entry and 4.2 us after a reset ends.
;
; Host interface (thread 0). Inbox: one byte per ROTF data byte, in order
; (POP blocks until it comes; a resend after a NACK uses the same byte).
; Outbox: one byte per host frame ACKed: the command (0, 1 or 2), N, @E, @H,
; @L, then each WOTF data byte. Nothing for a NACKed frame or ROTF data.
;
; Limits. Clocks of 20 to 60 MHz (the .assert lines; 64 T must fit a SETD).
; Only SRST, ROTF and WOTF are acted on; any other command is ACKed, pushed
; and ignored. N = 0 sends or takes no data. Entry is recognised from the
; idle state only (after activation a long low is a communication reset).
; No high-speed mode, no SWIM CSR.
;
; TASK.md facts relied on: K8.1, K8.2 (open drain, pull-up), K8.3, K8.4
; (entry sequence), K8.5, K8.11 (sync, 50 us), K8.6, K8.13 (T, 3 %), K8.7,
; K8.8 (bit shapes and threshold), K8.9 (frames, parity, ack), K8.10, K8.19
; (low times and ack placement for the decoder), K8.12 (communication reset),
; K8.15 (resend after NACK), K8.16, K8.17 (commands and their frames).

        .equ CLK_HZ, 60000000
        .equ SWIM, 4                    ; uio4

        .assert CLK_HZ >= 20000000, "below 20 MHz a '1' is too short for the loops"
        .assert CLK_HZ <= 60000000, "above 60 MHz 64 T no longer fits a SETD"

; slots (2 cycles) per x T is x * CLK_HZ / 16e6
        .equ US,     CLK_HZ / 1000000                   ; cycles per us (entry timer)
        .equ SYNCD,  2 * CLK_HZ / 1000000               ; 4 us before a sync
        .equ SYNCH,  CLK_HZ / 250000                    ; half of 128 T
        .equ TB,     (22 * CLK_HZ + 8000000) / 16000000 ; bit period, 22 T
        .equ LOW1,   (2 * CLK_HZ + 8000000) / 16000000  ; '1' low, 2 T
        .equ LOW0A,  20 * CLK_HZ / 16000000             ; '0' low, 20 T
        .equ LOW0,   LOW0A * (LOW0A <= TB - 5) + (TB - 5) * (LOW0A > TB - 5)
        .equ L1,     LOW1 + 1                           ; WAITD counts (low = L - 1)
        .equ L0,     LOW0 + 1
        .equ SAMPLE, (17 * CLK_HZ / 1000000 - 104) / 32 ; about 8.5 T after the edge
        .equ RSTN,   64 * CLK_HZ / 16000000 - 3         ; 64 T after the edge
        .equ RSTD,   RSTN - SAMPLE - 5
        .equ K1,     28 * CLK_HZ / 16000000 - 3 - SAMPLE - 9  ; 28 T after a '1'
        .equ K0,     14 * CLK_HZ / 16000000 - 7         ; 14 T after a '0' rises
        .equ K2,     28 * CLK_HZ / 16000000 - L1 - 13   ; 28 T after our ack of @L

        .assert SYNCH <= 255, "sync half too long"
        .assert RSTD <= 255, "reset timeout too long"
        .assert TB - L0 >= 4, "no time between bits"

; ---------------------------------------------------------------- entry
; r1 previous interval (us), r2 length of the current run of equal
; intervals, r3 nonzero while that run is at half the run before it (which
; had at least 4 equal intervals). r0 the new interval, r4 the reference.
        .org 0
start:  OD    SWIM
        LDI   r5, US
        LDI   r1, 0
        LDI   r2, 0
        LDI   r3, 0
        WTR   SWIM
        SETT  r5                        ; 1 us ticks
eloop:  WTR   SWIM
        RDT   r0                        ; us since the last rising edge
        SETT  r5
        MOV   r4, r1
        MOV   r1, r0
        CALL  near
        BCC   ediff
        INC   r2                        ; same as the one before
        CMPI  r3, 0
        BEQ   eloop
        CMPI  r2, 4
        BNE   eloop
        BRA   dosync                    ; 4 periods, then 4 at half: active
ediff:  CMPI  r2, 4
        BCS   enew
        SHR   r4
        CALL  near                      ; half the one before?
        BCC   enew
        LDI   r3, 1
        LDI   r2, 1
        BRA   eloop
enew:   LDI   r3, 0
        LDI   r2, 1
        BRA   eloop

; C = 1 if |r0 - r4| < r4 / 8. Uses r6, r7.
near:   MOV   r7, r0
        SUB   r7, r4
        BCC   near1
        NEG   r7
near1:  MOV   r6, r4
        SHR   r6
        SHR   r6
        SHR   r6
        CMP   r7, r6
        RET

; ---------------------------------------------------------------- sync
creset: WT1   SWIM                      ; communication reset: wait for the rise
dosync: LDI   r6, 2
        SETT  r6                        ; 2 cycles = 1 slot per tick from here on
        WAITD SYNCD
        CLR   SWIM
        WAITD SYNCH
        WAITD SYNCH
        SET   SWIM                      ; low for 128 T

; ---------------------------------------------------------------- commands
cmdloop:
        CALL  hcmd
        CMPI  r4, 1
        BEQ   rotf
        CMPI  r4, 2
        BNE   cmdloop                   ; SRST (and anything else): done
wotf:   CALL  hbyte                     ; N
        MOV   r5, r4
        CALL  hbyte                     ; @E
        CALL  hbyte                     ; @H
        CALL  hbyte                     ; @L
wloop:  CMPI  r5, 0
        BEQ   cmdloop
        CALL  hbyte                     ; data byte, pushed
        DEC   r5
        BRA   wloop

rotf:   CALL  hbyte                     ; N
        MOV   r5, r4
        CALL  hbyte                     ; @E
        CALL  hbyte                     ; @H
        CALL  hbyte                     ; @L
        SETD  K2                        ; first header 28 T after our ack of @L
rnext:  CMPI  r5, 0
        BEQ   cmdloop
        POP   r4                        ; the byte to read out
rsend:  MOV   r7, r4                    ; r7 = b << 8 | parity << 7 | 1 << 6 (end mark)
        SWAP  r7
        MOV   r1, r7
        MOV   r3, r1
        SHR   r3
        SHR   r3
        SHR   r3
        SHR   r3
        XOR   r1, r3
        MOV   r3, r1
        SHR   r3
        SHR   r3
        XOR   r1, r3
        MOV   r3, r1
        SHR   r3
        XOR   r1, r3                    ; bit 8 = parity of the byte
        SHR   r1
        ANDI  r1, 0x80
        ORI   r1, 0x40
        OR    r7, r1
        LDI   r3, 1                     ; then one host bit: the ack
        SETC                            ; header '1'
        BP0   SWIM, busy
        WAITD 0                         ; timing: the host's ack edge (or our ack of @L), POP, PUSH
        SETD  0                         ; restart the bit grid here, also when late
        CALL  txbit
        CALL  rx
        ANDI  r1, 1
        BEQ   rsend                     ; NACK: the same byte again
        DEC   r5
        BRA   rnext

; Line low when we were about to pull it: a reset if it stays low 64 T.
busy:   SETT  r6
        SETD  RSTN
        WT1T  SWIM
        BCS   creset
        BRA   cmdloop

; ---------------------------------------------------------------- host frame
; hcmd: a 3-bit command frame, hbyte: an 8-bit byte frame. Receives it,
; ACKs or NACKs it (and on NACK receives it again), returns the value in r4
; and pushes it to the outbox. Uses r0 (return address), r1, r2, r3, r7.
hcmd:   LDI   r4, 5                     ; header, 3 bits, parity
        BRA   hf
hbyte:  LDI   r4, 10                    ; header, 8 bits, parity
hf:     RDLR  r0
hfr:    MOV   r3, r4
        LDI   r2, 0
        LDI   r1, 0
        CALL  rx
        ANDI  r2, 1                     ; 0: parity right
        CMPI  r2, 1                     ; C = 1 (ACK) if r2 = 0
        LDW   r7, 0x8000                ; one bit, then the end mark
        BP0   SWIM, busy
        WAITD 0                         ; timing: set by rx after the host's last edge
        SETD  0                         ; restart the bit grid here, also when late
        CALL  txbit
        CMPI  r2, 0
        BNE   hfr                       ; NACKed: the host sends it again
        SHR   r1
        MOV   r4, r1
        ANDI  r4, 0xFF
        PUSH  r4
        JMPR  r0

; ---------------------------------------------------------------- bits
; rx: receive r3 host bits into r1 (RCL, last bit in bit 0); r2 bit 0 ^= each
; bit. Returns with DEADLINE set to the slot two before our next bit: 28 T
; after the last falling edge if the last bit was '1', 14 T after its rising
; edge if '0'. A low of 64 T goes to creset.
rx:
rxl:    WT0   SWIM                      ; level, not edge: a late look still sees the bit
        SETT  r6                        ; NOW = slots since the edge (plus 2 or 3 cycles)
        WAITD SAMPLE
        RDC   SWIM                      ; C = level: still low means '0'
        RCL   r1
        XOR   r2, r1
        BP1   SWIM, rx1
        SETD  RSTD                      ; deadline 64 T after the edge
        WT1T  SWIM
        BCS   creset
        DJNZ  r3, rxl
        SETD  K0
        RET
rx1:    DJNZ  r3, rxl
        SETD  K1
        RET

; txbit: C = first bit, r7 = the rest MSB first followed by a '1' end mark.
; Call it right after a SETD 0 (the deadline of the first falling edge is
; then two slots before it). Bits start every TB slots; returns right after the last
; bit's rising edge.
txbit:  CLR   SWIM
        BCC   t0
        WAITD L1
        SET   SWIM
        SHL   r7                        ; C = next bit, Z = end mark gone
        BNE   w1
        RET
w1:     WAITD TB - L1
        BRA   txbit
t0:     WAITD L0
        SET   SWIM
        SHL   r7
        BNE   w0
        RET
w0:     WAITD TB - L0
        BRA   txbit
