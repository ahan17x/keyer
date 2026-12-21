; eeprom24xx.s -- Keyer as the I2C controller (Standard-mode, ~97 kHz) of a
; 24XX01-class EEPROM (128 bytes, 8-byte pages, one word-address byte).
;
; What it does. Thread 0 takes commands from its inbox and runs them on the
; bus, one after another:
;   write: n (1..8), addr (0..127), n data bytes (addr + n <= 128).
;          One transaction S A0 addr d.. P per page touched: the bytes up to
;          the page end, then the rest at the next page's start (KT46.12).
;          After every write STOP it waits >= 5.1 ms before the next START
;          (tWC, KT46.13, KT46.14, KT46.18: no ACK polling).
;   read:  0x80|n (n 1..8), addr. One transaction S A0 addr Sr A1 d1..dn P,
;          ACK after every byte but the last, NACK after the last, then STOP
;          (KT46.8, KT46.15). The n bytes go to the outbox in order.
;   Nothing else is sent to the outbox. ACKs are not checked.
;
; Pins. SCL = uio4, SDA = uio5, both open drain (OD): the core never drives
; either line high; the pull-ups hold them high from reset until the first
; START, whose SDA fall is the first edge (KT46.1, KT46.2).
;
; Timing (KT46.3, KT46.4, KT46.5, KT46.6, KT46.7). One timer tick
; TICK = CLK_HZ/400000 + 4 cycles (154 at 60 MHz, 129 at 50 MHz, about
; 2.57 us). Per bit: SCL falls; +1 tick SDA changes; +1 tick SCL rises;
; +2 ticks SCL falls (bit 4 ticks = 10.27 us, 97.4 kHz at 60 MHz).
; tLOW = tHIGH = tHD;STA = tSU;STA = tSU;STO = tBUF = 2 ticks (5.13 us),
; tSU;DAT 2 ticks for our changes, 1.68 us for the EEPROM's (it drives
; 3.45 us after SCL falls). Read bits are sampled 1 tick into SCL high.
; Control byte 1010 000 R/W: A0 write, A1 read (KT46.9, KT46.10, KT46.11).
;
; Host interface: thread 0's inbox (commands) and outbox (read bytes).
; Thread 1 is not used.
;
; Limits. Any CLK_HZ whose tick holds the per-tick code (a few slots;
; checked by --check-timing at 60 and 50 MHz); SCL scales with CLK_HZ.
; Data bytes of a write are popped during the transaction and read bytes
; pushed during it: the host must keep the inbox ahead of the bus and
; drain the outbox (a blocking POP or PUSH stretches SCL low).
; Commands are not validated (n, addr out of range give undefined bus
; traffic). Decoded as sigrok i2c + eeprom24xx (KT46.17, KT46.19, KT46.21).
;
; TASK.md facts relied on: KT46.1 KT46.2 KT46.3 KT46.4 KT46.5 KT46.6 KT46.7
; KT46.8 KT46.9 KT46.10 KT46.11 KT46.12 KT46.13 KT46.14 KT46.15 KT46.17
; KT46.18 KT46.19 KT46.21.
;
; Registers: r0 byte, r1 ack level, r2 count, r3 address, r4 scratch,
; r5 chunk, r6 bit counter, r7 timer period.

        .equ CLK_HZ, 60000000
        .equ SCL, 4
        .equ SDA, 5
        .equ TICK, CLK_HZ / 400000 + 4          ; cycles per quarter bit
        .equ TWC_CYC, CLK_HZ / 200 + CLK_HZ / 10000   ; 5.1 ms
        .equ WR_LOOPS, TWC_CYC / (250 * TICK) + 1     ; WAITD 250 loops
        .assert TICK < 65536, "TICK must fit the timer"
        .assert WR_LOOPS * 250 * TICK >= CLK_HZ / 200, "tWC wait under 5 ms"

reset:
        od      SCL                     ; release both lines (pull-ups high)
        od      SDA

main:
        pop     r2                      ; command byte
        cmpi    r2, 0x80
        bcc     cmd_read

; ---------------------------------------------------------------- write
cmd_write:
        pop     r3                      ; word address
wr_chunk:
        mov     r4, r3                  ; chunk = min(n, 8 - addr mod 8)
        andi    r4, 7
        ldi     r5, 8
        sub     r5, r4
        cmp     r2, r5                  ; C = n < room
        bcc     wr_room
        mov     r5, r2
wr_room:
        sub     r2, r5                  ; bytes left after this chunk
        call    start
        ldi     r0, 0xA0
        call    txbyte
        mov     r0, r3
        call    txbyte
        add     r3, r5                  ; next page's start
wr_data:
        pop     r0                      ; data byte (host keeps the inbox ahead)
        call    txbyte
        djnz    r5, wr_data             ; bound 8
        call    stop
        ldi     r4, WR_LOOPS            ; tWC: no START for >= 5.1 ms
wr_wait:
        waitd   250
        djnz    r4, wr_wait
        cmpi    r2, 0
        bne     wr_chunk                ; bound 1
        jmp     main

; ---------------------------------------------------------------- read
cmd_read:
        andi    r2, 0x7F                ; n
        pop     r3                      ; word address
        call    start
        ldi     r0, 0xA0
        call    txbyte
        mov     r0, r3
        call    txbyte
        waitd   1                       ; repeated START
        set     SDA                     ; (already released)
        waitd   1
        set     SCL
        waitd   2                       ; tSU;STA
        clr     SDA                     ; Sr
        waitd   2                       ; tHD;STA
        clr     SCL
        ldi     r0, 0xA1
        call    txbyte
rd_loop:
        ldi     r1, 0                   ; ACK
        cmpi    r2, 1
        bne     rd_ack
        ldi     r1, 1                   ; NACK after the last byte
rd_ack:
        call    rxbyte
        push    r0                      ; host drains the outbox
        djnz    r2, rd_loop             ; bound 8
        call    stop
        jmp     main

; ---------------------------------------------------------------- bus primitives
; Each leaves SCL low at a tick (the anchor of the next WAITD), except stop.

; START from a free bus: SDA falls, 2 ticks later SCL falls.
start:
        ldw     r7, TICK
        sett    r7
        clr     SDA                     ; S
        waitd   2                       ; tHD;STA
        clr     SCL
        ret

; STOP: SDA low, SCL rises, SDA rises; then tBUF.
stop:
        waitd   1                       ; timing: after a read the last byte is pushed to the outbox before this; the host drains it
        clr     SDA
        waitd   1
        set     SCL
        waitd   2                       ; tSU;STO
        set     SDA                     ; P
        waitd   2                       ; tBUF
        ret

; Send r0[7:0] MSB first, then a 9th clock with SDA released (ACK, unchecked).
txbyte:
        swap    r0                      ; byte to [15:8]
        ldi     r6, 8
tx_bit:
        waitd   1                       ; timing: the write path pops the next data byte from the inbox before this; the host keeps it ahead of the bus
        shl     r0                      ; C = next bit
        wrc     SDA
        waitd   1
        set     SCL
        waitd   2
        clr     SCL
        djnz    r6, tx_bit
        waitd   1
        set     SDA                     ; release for the ACK
        waitd   1
        set     SCL
        waitd   2
        clr     SCL
        ret

; Receive a byte into r0 MSB first, then send r1[0] as the 9th bit
; (0 = ACK, 1 = NACK).
rxbyte:
        ldi     r0, 0
        ldi     r6, 8
rx_bit:
        waitd   1                       ; timing: the read path pushes the last byte to the outbox before this; the host drains it
        set     SDA                     ; release: the EEPROM drives
        waitd   1
        set     SCL
        waitd   1
        rdc     SDA                     ; sample 1 tick into SCL high
        rcl     r0
        waitd   1
        clr     SCL
        djnz    r6, rx_bit
        waitd   1
        outr    SDA, r1                 ; ACK low or NACK released
        waitd   1
        set     SCL
        waitd   2
        clr     SCL
        ret
