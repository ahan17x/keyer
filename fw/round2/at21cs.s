; at21cs.s: Keyer as an AT21CS01 single-wire serial EEPROM (the device).
;
; What it does. Answers reset and discovery, the EEPROM (Ah) and Security
; Register (Bh) reads and writes, the Manufacturer ID (Ch) and the speed
; opcodes (Dh, Eh) on SI/O, in High Speed Mode (HS) and Standard Speed Mode
; (SS). The host keeps the memory and the address pointer.
;
; Pins.  uio4 = SI/O, open drain, external pull-up. Nothing else is used.
; Threads. Thread 0 only, started by the host at address 0.
;
; Host interface.
;   inbox 0, first byte, before the first edge: bits 2:0 slave address, bit 3
;     Security Register locked, bit 4+z ROM zone z (0..3) read-only. Every
;     later byte is one byte of Ah/Bh read data. It is taken at the falling
;     edge of its first bit, so a byte that is not sent is never taken.
;   outbox 0, records of two bytes: 5Ah 00h reset answered; 44h v device
;     address ACKed; 41h v memory address ACKed; 57h v data byte ACKed;
;     53h n write of n bytes committed by a Stop.
;
; Timing. The timer tick is 1 us in HS and 4 us in SS and starts at each
; falling edge, so one set of tick counts serves both speeds:
;                         ticks    HS us   allowed   SS us    allowed
;   input bit sampled     3        3       2..6      12       8..24
;   own 0 let go          4        4       2..6      16       8..24
;   high = Start/Stop,
;   low = reset, after    35..36   36      24..150,  144      96..600,
;                                          16..48             64..480
;   discovery let go      16       16      8..24     (always HS)
; A level is believed only if it is still there after more than 0.5 us, and
; an input bit is two equal samples more than 0.5 us apart: that is the SS
; noise filter, harmless in HS. An own 0 starts at most 0.88 us after the edge
; (first bit of a read byte at 50 MHz), an ACK a little earlier.
;
; A record is pushed after its ACK frame has ended, so a reset that begins
; where an ACK was due leaves no record.
;
; Limits. CLK_HZ 45 to 63 MHz (a tick must fit 8 bits). The host must keep the
; outbox from filling: two bytes per nine bit frames at most. A write is not
; limited to 8 bytes here and opcodes 1, 2, 7h are not answered: neither is
; ever sent (TASK.md).
;
; Facts (TASK.md): KR29.1 to KR29.8, KR29.10 to KR29.18, KR29.20 to KR29.23,
; KR29.25 to KR29.36.
;
; Registers. r0 byte being shifted, r1 r2 scratch, r3 host configuration,
; r4 data bytes ACKed in this write, r5 record tag of the byte being received
; (0: NACK it), r6 device address byte; in reads 0..2 = next ID byte, 3 =
; memory, r7 tick period (HS_TICK or SS_TICK).

.equ CLK_HZ, 60000000
.equ SIO, uio4

.equ HS_TICK, CLK_HZ / 1000000          ; 1 us
.equ SS_TICK, 4 * HS_TICK               ; 4 us
.equ NOISE, (CLK_HZ + 1999999) / 2000000 ; longest noise pulse, 0.5 us, in cycles
.equ N_EDGE, (NOISE - 3) / 2            ; DELAY: level looked at again NOISE + 2 cycles after an edge
.equ N_SAMP, (NOISE + 1) / 2            ; DELAY between two samples: more than NOISE + 2 cycles
.equ T_SAMP, 3
.equ T_HLD0, 4
.equ T_DISC, 16
.equ T_LONG, 36

.assert SS_TICK <= 255, "CLK_HZ above 63 MHz: the SS tick does not fit 8 bits"
.assert 2 * N_EDGE + 22 <= HS_TICK, "CLK_HZ too low: an own 0 would start later than 1 us"

        od    SIO                       ; open drain, released
        pop   r3                        ; host configuration
        ldi   r0, 0
        ldi   r7, HS_TICK
        sett  r7
; ---- not for us, or over: follow the line until a Start or a reset
ign:    call  nf
        bra   ign

; ---- wait for the next bit frame; back 0.6 us after its falling edge with
;      the timer started at the edge. A long high goes to start, a long low
;      to reset (LR is then dead).
nf:     setd  T_LONG
nf1:    wt1t  SIO
        bcs   reset
        delay N_EDGE + 1
        bp0   SIO, nf1                  ; a short high: noise inside a low
        setd  T_LONG
        wt0t  SIO
        bcs   start
nfe:    sett  r7
        delay N_EDGE
        bp1   SIO, nf                   ; a short low: noise inside a high
        ret

; ---- the bit the master sends in this frame, to C and r1
samp:   waitd T_SAMP
sa1:    inr   r1, SIO
        delay N_SAMP
        inr   r2, SIO
        cmp   r1, r2
        bne   sa1                       ; noise: at most one pulse a frame
        shr   r1
        ret

; ---- reset: answer the discovery request
reset:  ldi   r7, HS_TICK
        ldi   r0, 0                     ; nothing to commit
        wt1   SIO
        wt0   SIO
        sett  r7
        clr   SIO
        waitd T_DISC
        set   SIO
        ldi   r1, 0x5A
        push  r1
        push  r0
        bra   ign

; ---- Start or Stop: commit a write that stands at a byte boundary
start:  swap  r0
        cmpi  r0, 1                     ; r0 was 0100h: no bit since the last ACK
        bne   st1
        cmpi  r4, 0
        beq   st1
        ldi   r1, 0x53
        push  r1
        push  r4
st1:    ldi   r4, 0
        ldi   r5, 0x44
        ldw   r0, 0x0100
        wt0   SIO                       ; no limit here: a second timeout would look away
        call  nfe
        bra   rx2

; ---- receive a byte
rxb:    ldw   r0, 0x0100                ; the marker leaves bit 15 with the eighth bit
rx1:    call  nf
rx2:    call  samp
        rcl   r0
        bcc   rx1
        cmpi  r5, 0x44
        beq   dev
        cmpi  r5, 0
        beq   ign                       ; read-only: NACK

; ---- ACK, then the record
ack:    call  nf
        clr   SIO
        waitd T_HLD0
        set   SIO
        delay 1                         ; the release passes the synchroniser
        tstp  SIO
        beq   ign                       ; still low: a reset began here, no ACK
        push  r5
        push  r0
        cmpi  r5, 0x44
        beq   devok
        cmpi  r5, 0x41
        beq   memok
        inc   r4                        ; a data byte
        bra   rxb

; ---- memory address ACKed: is the place read-only?
memok:  ldi   r2, 4                     ; Bh: configuration bit 3
        cmpi  r6, 0xB0
        bcc   mo1
        mov   r2, r0                    ; Ah: bit 4 + zone
        shr   r2
        shr   r2
        shr   r2
        shr   r2
        shr   r2
        andi  r2, 3
        addi  r2, 5
mo1:    mov   r1, r3
mo2:    shr   r1
        djnz  r2, mo2                   ; bound 8
        ldi   r5, 0x57
        bcc   rxb
        ldi   r5, 0
        bra   rxb

; ---- device address byte received: ACK it?
dev:    mov   r1, r0
        shr   r1
        xor   r1, r3
        andi  r1, 7
        bne   ign                       ; another slave
        mov   r1, r0
        andi  r1, 0xF1                  ; opcode and R/W
        cmpi  r1, 0xA0
        bcs   ign
        cmpi  r1, 0xB2
        bcs   ack                       ; A0 A1 B0 B1
        cmpi  r1, 0xC1
        beq   ack
        cmpi  r1, 0xD0
        beq   ack
        cmpi  r1, 0xE0
        beq   ack
        ldi   r2, 0xE1                  ; "are you in HS?"
        cmpi  r7, HS_TICK
        beq   dv1
        ldi   r2, 0xD1                  ; "are you in SS?"
dv1:    cmp   r1, r2
        beq   ack
        bra   ign

; ---- device address byte ACKed (r1 = opcode and R/W)
devok:  mov   r6, r0
        ldi   r5, 0x41
        cmpi  r1, 0xB2
        bcc   dk1
        shr   r1
        bcc   rxb                       ; write: the memory address follows
        ldi   r6, 3
        bra   txm
dk1:    ldi   r6, 0
        cmpi  r1, 0xC1
        beq   txid
        cmpi  r1, 0xD0
        beq   toss
        cmpi  r1, 0xE0
        bne   over                      ; C1h went to txid; D1h, E1h end here
        ldi   r7, HS_TICK
        bra   tos1
toss:   ldi   r7, SS_TICK
tos1:   sett  r7                        ; the new speed holds from here
over:   jmp   ign

; ---- send a byte: from the host (txm) or of the Manufacturer ID (txid)
txid:   ldi   r0, 0                     ; 00h D2h 00h
        cmpi  r6, 1
        bne   ti1
        ldih  r0, 0xD2
ti1:    inc   r6
        cmpi  r6, 3
        bne   ti2
        ldi   r6, 0
ti2:    ldi   r1, 8
tx1:    call  nf
        bra   tx2
txm:    ldi   r1, 8
        call  nf
        pop   r0
        swap  r0
tx2:    shl   r0
        wrc   SIO                       ; 0: pull, 1: let go
        waitd T_HLD0                    ; timing: the pop above finds its byte there (host interface)
        set   SIO
        djnz  r1, tx1                   ; bound 8
        call  nf
        call  samp
        bcs   over                      ; NACK: the read is over
        cmpi  r6, 3
        beq   txm
        bra   txid
