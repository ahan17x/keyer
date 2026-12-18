; mcp230xx.s: Keyer as the I2C controller (master) of MCP23017 I/O expanders.
;
; What it does. Thread 0 takes messages from its inbox and performs each one
; as an I2C transfer, then reports in its outbox (TASK.md T2-41):
;   write  A, R, N, d1..dN : S, control(W), R, d1..dN, P
;   read   0x80|A, R, N    : S, control(W), R, Sr, control(R), N bytes, P
;                            (ACK every byte but the last, NACK the last, KT41.5)
; Control byte ((0x20 | A) << 1) | R/W (KT41.6). If the control byte after S
; is NACKed, P follows at once, the outbox gets 0x01 and a write's data
; bytes are popped and dropped. Otherwise the outbox gets 0x00, then for a
; read the N bytes read, in order. All other ACK bits are ignored.
;
; Pins. SCL = uio4, SDA = uio5, both open drain (OD 4, OD 5; KT41.17), so
; SDA is only ever pulled low or released and the expander can always pull
; it low. Both stay released (high) from reset until the first START.
;
; Host interface. T0 inbox: messages back to back as above (A = 0..7,
; R = 0x00..0x15, N = 1..8). T0 outbox: 0x00 or 0x01 per message, then the
; read bytes. Thread 1 is not used.
;
; Timing. One timer tick Q = CLK_HZ / 400000 + 1 cycles (just over a quarter
; of a 10 us SCL period; 151 cycles at 60 MHz, 126 at 50 MHz). Every bus
; edge is the instruction after a WAITD, so it lands on the tick grid. Per
; bit, ticks after the SCL fall: 1 SDA change (2.5 us: after the fall,
; <= 3.45 us after it, 2.5 us before the rise, KT41.15), 2 SCL rise (low
; 5 us >= 4.7, KT41.11), 3 sample SDA, 4 SCL fall (high 5 us >= 4.0,
; rise to rise 4Q >= 10.0 us, KT41.10, 11). START: SDA fall, 2 ticks, SCL
; fall (tHD;STA 5 us, KT41.12). Sr: SDA released at tick 1, SCL rise at 2,
; SDA fall at 4 (tSU;STA 5 us >= 4.7, KT41.13), SCL fall at 6. STOP: SDA
; low at tick 1, SCL rise at 2, SDA rise at 4 (tSU;STO 5 us, KT41.14); the
; timer restarts per message and the next START comes 2 ticks after it at
; the earliest (tBUF 5 us >= 4.7, KT41.14). Bus facts KT41.1-4 (START, STOP,
; SDA changes only while SCL is low, 9 pulses per byte MSB first, ACK).
; Expander data and ACK appear up to 3.45 us after an SCL fall (KT41.16);
; SDA is sampled 7.5 us after the fall.
;
; Limits. Thread 0 only. Requires the outbox to be drained by the host (a
; full outbox stalls the bus with SCL low). A POP of a write data byte or a
; PUSH can stall the bus if the inbox runs dry or the outbox is full; the
; judge queues every message at the start and drains the outbox. Clock:
; at least 16 MHz (the slots between ticks; the timing check enforces it).
;
; Facts relied on (TASK.md): KT41.1, 2, 3, 4, 5, 6, 8, 10, 11, 12, 13, 14,
; 15, 16, 17.

        .equ CLK_HZ, 60000000
        .equ Q, CLK_HZ / 400000 + 1     ; timer tick, cycles (quarter SCL period plus one)
        .assert CLK_HZ >= 16000000, "mcp230xx.s needs CLK_HZ >= 16 MHz"
        .equ SCL, 4
        .equ SDA, 5

reset:
        od      SCL                     ; open drain, released: both lines stay high
        od      SDA

msg:
        pop     r0                      ; A, or 0x80 | A for a read
        pop     r1                      ; R
        pop     r2                      ; N
        ldw     r7, Q
        sett    r7                      ; restart the tick grid for this transfer
        waitd   2                       ; tBUF since the last STOP
        clr     SDA                     ; START
        waitd   2                       ; tHD;STA
        clr     SCL
        mov     r3, r0                  ; control byte, write
        andi    r3, 7
        ori     r3, 0x20
        shl     r3
        call    txbyte
        bcs     nack
        ldi     r5, 0
        push    r5                      ; 0x00: control byte ACKed
        mov     r3, r1                  ; register address
        call    txbyte
        cmpi    r0, 0x80
        bcs     wr_loop                 ; r0 < 0x80: a write

        ; read: Sr, control(R), N bytes
        waitd   1
        set     SDA                     ; release (the expander frees its ACK)
        waitd   1
        set     SCL
        waitd   2                       ; tSU;STA
        clr     SDA                     ; Sr
        waitd   2                       ; tHD;STA
        clr     SCL
        mov     r3, r0
        andi    r3, 7
        ori     r3, 0x20
        shl     r3
        ori     r3, 1                   ; R/W = 1
        call    txbyte                  ; its ACK is ignored
rd_loop:
        ldi     r5, 0                   ; ACK
        cmpi    r2, 1
        bne     rd_ack
        ldi     r5, 1                   ; NACK the last byte
rd_ack:
        call    rxbyte
        djnz    r2, rd_loop             ; bound 8
        call    stop
        jmp     msg

wr_loop:
        pop     r3                      ; next data byte
        call    txbyte
        djnz    r2, wr_loop             ; bound 8
        call    stop
        jmp     msg

nack:
        call    stop
        ldi     r5, 1
        push    r5                      ; 0x01: control byte NACKed
        cmpi    r0, 0x80
        bcc     msg                     ; a read has no data bytes
drop:
        pop     r3                      ; drop the write's data bytes
        djnz    r2, drop                ; bound 8
        jmp     msg

; txbyte: send r3[7:0] MSB first, then release SDA for the ACK pulse.
; Entry and exit: SCL just fell at the current deadline. Returns C = SDA in
; the 9th pulse (0 ACK, 1 NACK). Uses r3, r4.
txbyte:
        swap    r3                      ; byte to bits 15:8
        ori     r3, 0x80                ; ninth bit 1: release for the ACK
        ldi     r4, 9
tx_bit:
        shl     r3                      ; C = next bit
        waitd   1                       ; timing: after a POP or PUSH that does not block (inbox queued, outbox drained)
        wrc     SDA
        waitd   1
        set     SCL
        waitd   1
        rdc     SDA                     ; C = SDA (the ACK bit in the 9th pulse)
        waitd   1
        clr     SCL
        djnz    r4, tx_bit
        ret

; rxbyte: read 8 bits into r3 MSB first (SDA released), then send r5[0] as
; the ACK bit (0 ACK, 1 NACK) and push the byte while SCL is high.
; Entry and exit: SCL just fell at the current deadline. Uses r3, r4.
rxbyte:
        ldi     r3, 0
        ldi     r4, 8
rx_bit:
        waitd   1                       ; timing: after a PUSH that does not block (outbox drained)
        set     SDA                     ; release: the expander drives the data
        waitd   1
        set     SCL
        waitd   1
        rdc     SDA
        rcl     r3                      ; shift the bit in at bit 0
        waitd   1
        clr     SCL
        djnz    r4, rx_bit
        waitd   1
        outr    SDA, r5                 ; ACK (low) or NACK (released)
        waitd   1
        set     SCL
        waitd   1
        push    r3                      ; the byte read, while SCL is high
        waitd   1                       ; timing: after a PUSH that does not block (outbox drained)
        clr     SCL
        ret

; stop: P. Entry: SCL just fell at the current deadline. Exit: bus idle.
stop:
        waitd   1
        clr     SDA
        waitd   1
        set     SCL
        waitd   2                       ; tSU;STO
        set     SDA                     ; STOP
        ret
