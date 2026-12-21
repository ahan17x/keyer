; rtc8564.s: Keyer thread 0 as an Epson RTC-8564 real-time clock, I2C slave
; at 7-bit address 0x51 (0xA2 write, 0xA3 read; KT34.1). Keyer keeps no
; time: the host supplies every byte the master reads and is told every
; register byte the master writes.
;
; Pins (KT34.9): SCL = uio4 (pin 4), input only: never driven, never
;   stretched. SDA = uio5 (pin 5), open drain (OD 5): pulled low or
;   released, never driven high. Nothing else is touched.
;
; Bus (KT34.3-KT34.6, KT34.14-KT34.18): START = SDA falls while SCL is
;   high, STOP = SDA rises while SCL is high, Sr = a START before the STOP.
;   Bytes MSB first, the ninth clock carries the ACK.
;   - write  S A2 R D0..Dn-1 P: ACK every byte; Dk goes to register R + k,
;     the number wraps 0x0F -> 0x00 (KT34.6).
;   - read   S A2 R Sr A3 then n bytes: ACK A2, R, A3; send inbox bytes;
;     master ACKs each but the last, NACKs the last; after the NACK SDA stays
;     released until the next START (KT34.5).
;   - any other address byte after a START: no ACK, SDA untouched until the
;     next START (S or Sr) (KT34.2).
;
; Host interface (thread 0):
;   inbox  : the bytes sent in reads, in order, all 8 bits unchanged
;            (KT34.7, KT34.8). One byte is popped at the ACK of 0xA3 and one
;            at each master ACK of a byte read; none after a NACK.
;   outbox : per data byte written, two bytes: register number (0x00-0x0F),
;            then the byte. Nothing for R itself, reads or other addresses.
;
; Timing (KT34.10-KT34.13, KT34.17): no timer is used. Every SDA change is
;   made a few slots after the SCL fall it answers is seen through the pin
;   synchroniser: never in the cycle of the fall (hold >= 0 ns), and the
;   longest path from a fall to the pin write is under MAX_RESP_CYC core
;   cycles, which the .assert below keeps within tVD;DAT = tVD;ACK =
;   3.45 us. SDA is sampled just after the SCL rise is seen; START and
;   STOP are recognised by watching SDA for the whole SCL-high phase.
;
; Limits: Standard mode (100 kHz) and Fast mode timing are both far inside
;   the loop's reach at 50 and 60 MHz; the .assert sets the lowest clock.
;   The master must not stretch or hold SCL in ways outside KT34.10-12.
;   No clock stretching: a full outbox (host not draining) would delay an
;   ACK release (PUSH blocks), so the host must drain it as TASK.md says.
;
; Fact ids relied on: KT34.1, KT34.2, KT34.3-KT34.6, KT34.7, KT34.8,
;   KT34.9, KT34.10-KT34.12, KT34.13, KT34.14-KT34.18.

        .equ CLK_HZ, 60000000
        .equ SCL, 4
        .equ SDA, 5
        .equ MAX_RESP_CYC, 40           ; worst fall-to-SDA-write path, cycles (20 slots, with sync)
        .assert MAX_RESP_CYC * 1000000 < 345 * (CLK_HZ / 100), "CLK_HZ too low for tVD;DAT 3.45 us"

start:
        od      SDA                     ; open drain, released (no change on the pad)

; ---- idle: wait for a START (SDA falls while SCL is high) ------------------
idle:
        wtf     SDA
        bp0     SCL, idle               ; SDA fell with SCL low: a data bit, not a START

; ---- after a START: the address byte ---------------------------------------
got_start:
        call    rxbyte                  ; r0 = address byte (a START or STOP leaves through got_start / idle)
        cmpi    r0, 0xA2
        beq     addr_w
        cmpi    r0, 0xA3
        beq     addr_r
        jmp     idle                    ; another address: do not answer, wait for the next START

; ---- write: R, then data bytes ---------------------------------------------
addr_w:
        call    ack                     ; ACK 0xA2
        call    rxbyte                  ; register number R (an Sr or STOP leaves)
        mov     r3, r0
        andi    r3, 0x0F
        call    ack                     ; ACK R
wloop:
        call    rxbyte                  ; data byte, or Sr -> got_start, or STOP -> idle
        clr     SDA                     ; ACK it at once
        push    r3                      ; register number
        push    r0                      ; byte
        inc     r3
        andi    r3, 0x0F                ; 0x0F wraps to 0x00 (KT34.6)
        call    ack_hold                ; finish the ACK clock, release SDA
        jmp     wloop

; ---- read: send inbox bytes until the master NACKs -------------------------
addr_r:
        clr     SDA                     ; ACK 0xA3
        pop     r0                      ; first byte, taken at the ACK of 0xA3
        wt1     SCL                     ; ninth clock rise
        wt0     SCL                     ; ninth clock fall: first data bit goes out
txbyte:
        swap    r0                      ; byte into bits 15:8
        ldi     r2, 8
tx_bit:
        shl     r0                      ; C = next bit, MSB first
        wrc     SDA                     ; 0 pulls, 1 releases (SCL is low)
        wt1     SCL
        wt0     SCL
        djnz    r2, tx_bit
        set     SDA                     ; release after the eighth fall: the master acknowledges
        wt1     SCL                     ; ninth clock rise
        rdc     SDA                     ; C = 0 ACK, 1 NACK
        bcs     tx_nack
        pop     r0                      ; master ACKed: the next byte is read
        wt0     SCL
        jmp     txbyte
tx_nack:
        jmp     idle                    ; SDA stays released until the next START

; ---- ack: pull SDA for the ninth clock, release after its fall --------------
ack:
        clr     SDA
ack_hold:
        wt1     SCL
        wt0     SCL
        set     SDA
        ret

; ---- rxbyte: receive 8 bits into r0 ----------------------------------------
; Entered with SCL high (after a START) or low. Returns after the eighth
; fall with SCL low. A START inside (SDA falls while SCL high) jumps to
; got_start, a STOP (SDA rises while SCL high) jumps to idle.
rxbyte:
        ldi     r0, 0
        ldi     r2, 8
rx_bit:
        wt0     SCL                     ; SCL low
        wt1     SCL                     ; rise: sample
        rdc     SDA                     ; C = the bit
        bcs     rx_b1
        rcl     r0                      ; shift in 0
rx_hi0:
        bp0     SCL, rx_next            ; SCL fell: bit done
        bp0     SDA, rx_hi0
        jmp     idle                    ; SDA rose while SCL high: STOP
rx_b1:
        rcl     r0                      ; shift in 1
rx_hi1:
        bp0     SCL, rx_next
        bp1     SDA, rx_hi1
        jmp     got_start               ; SDA fell while SCL high: (repeated) START
rx_next:
        djnz    r2, rx_bit
        ret
