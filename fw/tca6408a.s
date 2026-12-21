; tca6408a.s: Keyer as the I2C controller (master) of two TI TCA6408A 8-bit
; I/O expanders at 7-bit addresses 0x20 and 0x21 (KT36.15). Thread 0 only.
;
; What it does: takes register commands from the host through thread 0's
; inbox, runs each as one Standard-mode (100 kHz) I2C transaction, and pushes
; every byte it reads to thread 0's outbox.
;
; Pins (open drain on both, KT36.13: OD mode, CLR pulls low, SET releases; the
; firmware never drives a line high; both lines have pull-ups):
;   SCL = uio4, SDA = uio5. Nothing else is used.
;
; Host interface (thread 0 inbox, commands back to back; A = address bit,
; device 0x20 + A; RR = register, KT36.16-KT36.18):
;   0b0A0000RR, V   write V to register RR (1 Output, 2 Polarity, 3 Config):
;                   S, 0x40|A<<1, ACK, RR, ACK, V, ACK, P. Nothing to the outbox.
;   0b1A0000RR      read register RR (0 Input, 1-3): S, 0x40|A<<1, ACK, RR, ACK,
;                   Sr, 0x41|A<<1, ACK, D, NACK, P (KT36.17, KT36.11, KT36.22).
;                   D is pushed to the outbox.
;   Bits 5:2 of a command are ignored. A write's value byte is popped before
;   the START, so no inbox wait ever falls inside a transaction.
;
; Bus timing (KT36.1-KT36.10, KT36.12): the timer ticks every quarter bit,
; QTR = ceil(CLK_HZ / 400 kHz) cycles (150 at 60 MHz, 125 at 50 MHz), and
; every edge the firmware makes is the instruction right after a WAITD, so it
; lands on the tick grid. Per bit: SCL falls at q0, SDA changes at q1, SCL
; rises at q2 and falls at q4 (SCL 5 us low, 5 us high, 10 us rise to rise).
; START/Sr hold 2 quarters, Sr setup 2 quarters, STOP setup 2 quarters, bus
; free at least 2 quarters, data setup 1 quarter. SDA is read at q3, a
; quarter after SCL rises (the slave answers 300 ns, at most 1 us, after SCL
; falls, KT36.20, and the read passes a two-cycle synchroniser).
;
; Limits: SCL is never read back (the expander does not stretch the clock,
; KT36.21, unverified). ACK/NACK from the expander is not checked: the
; transaction runs to its end whatever the slave answers. CLK_HZ must make
; QTR at least 8 cycles and at most 65535 (asserted below); the judged
; clocks are 60 MHz and 50 MHz.
;
; Facts relied on: KT36.1, KT36.2, KT36.3, KT36.4, KT36.5, KT36.6, KT36.7,
; KT36.8, KT36.9, KT36.10, KT36.11, KT36.12, KT36.13, KT36.15, KT36.16,
; KT36.17, KT36.18, KT36.20, KT36.21 (unverified), KT36.22.

        .equ CLK_HZ, 60000000
        .equ SCL, 4                         ; uio4
        .equ SDA, 5                         ; uio5
        .equ QTR, (CLK_HZ + 399999) / 400000    ; quarter bit in cycles: 2.5 us
        .assert QTR >= 8, "CLK_HZ too low for this firmware"
        .assert QTR <= 65535, "CLK_HZ too high for a 16-bit timer period"

; registers: r0 shift byte, r1 command, r2 write value, r3 bit count,
;            r4 address byte (write), r5 register byte, r6 read flag, r7 QTR

reset:
        od      SCL                         ; open drain, released (already high)
        od      SDA
        ldw     r7, QTR

main:
        pop     r1                          ; command byte
        mov     r4, r1
        andi    r4, 0x40                    ; A
        shr     r4
        shr     r4
        shr     r4
        shr     r4
        shr     r4                          ; A << 1
        ori     r4, 0x40                    ; 0x40 | A<<1: address, write
        mov     r5, r1
        andi    r5, 3                       ; RR
        mov     r6, r1
        andi    r6, 0x80                    ; read?
        bne     go
        pop     r2                          ; write: the value byte
go:
        sett    r7                          ; restart the quarter-bit grid
        clr     SDA                         ; START: SDA falls, SCL high
        waitd   2                           ; START hold 5 us
        clr     SCL
        mov     r0, r4
        call    send                        ; address, W
        mov     r0, r5
        call    send                        ; command byte = register
        cmpi    r6, 0
        bne     rd
        mov     r0, r2
        call    send                        ; value
        jmp     stop

rd:                                         ; repeated START; SCL fell at q0, SDA released
        waitd   2                           ; q2
        set     SCL
        waitd   2                           ; q4: Sr setup 5 us
        clr     SDA                         ; Sr
        waitd   2                           ; Sr hold 5 us
        clr     SCL
        mov     r0, r4
        ori     r0, 1                       ; address, R
        call    send
        ldi     r3, 8
        ldi     r0, 0
rbit:                                       ; SCL fell at q0; the expander drives SDA
        waitd   2                           ; q2
        set     SCL
        waitd   1                           ; q3
        rdc     SDA
        rcl     r0
        waitd   1                           ; q4
        clr     SCL
        djnz    r3, rbit                    ; bound 8
        waitd   2                           ; NACK: SDA stays released; q2
        set     SCL
        waitd   2                           ; q4
        clr     SCL

stop:                                       ; SCL fell at q0
        waitd   1                           ; q1
        clr     SDA
        waitd   1                           ; q2
        set     SCL
        waitd   2                           ; q4: STOP setup 5 us
        set     SDA                         ; STOP
        waitd   2                           ; bus free 5 us before the next START
        cmpi    r6, 0
        beq     main
        push    r0                          ; the byte read
        jmp     main

; send: r0 = byte; SCL low, the deadline at its fall (q0). Sends 8 bits MSB
; first, then clocks the ACK bit with SDA released. Returns with SCL just
; fallen and the deadline at that fall. Uses r0, r3.
send:
        swap    r0                          ; byte to bits 15:8
        ldi     r3, 8
sbit:
        shl     r0                          ; C = next bit
        waitd   1                           ; q1
        wrc     SDA
        waitd   1                           ; q2
        set     SCL
        waitd   2                           ; q4
        clr     SCL
        djnz    r3, sbit                    ; bound 8
        waitd   1                           ; q1: release SDA for the ACK
        set     SDA
        waitd   1                           ; q2
        set     SCL
        waitd   2                           ; q4
        clr     SCL
        ret
