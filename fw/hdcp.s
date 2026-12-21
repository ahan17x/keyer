; hdcp.s: Keyer as the HDCP Transmitter, the I2C master on the HDMI DDC lines
; (TASK T2-27). Thread 0 takes one transaction at a time from the host, runs
; it on the bus against the HDCP Receiver (an I2C slave at 7-bit 0x3A) and
; returns the bytes it read. No cryptography: bytes are moved, not computed.
;
; Pins (both open drain, pulled up; released at reset, so the bus is idle):
;   SCL = uio4 (pin 4)   driven low or released, never driven high
;   SDA = uio5 (pin 5)   driven low or released, never driven high
;
; Host interface (thread 0):
;   inbox, per transaction: H (bit 7: 1 = read, 0 = write; bits 6:0 = N,
;   1..127), then the offset, then for a write the N data bytes.
;   write: S 0x74 ACK offset ACK d0 ACK .. d(N-1) ACK P            (KT27.4)
;   read:  S 0x74 ACK offset ACK Sr 0x75 ACK d0 ACK .. d(N-1) NACK P  (KT27.3)
;   outbox: for a read, the N bytes in bus order; nothing for a write.
;   Bytes go in bus order both ways (KT27.2, little-endian values).
;
; Timing (KT27.9, 10, 13 to 16, 19 to 28). The thread-0 timer ticks every
; US cycles (1 us, rounded up). Each clock, counted from SCL's fall (t = 0):
;   t = 2 us  SDA set (data, ACK/NACK, release before Sr, pull-down before P)
;   t = 6 us  SCL released (low 6 us >= 4.7, SDA set 4 us before the rise)
;   t = 9 us  SDA sampled (receiver changes SDA at t = 1 us)
;   t = 11 us SCL pulled low (high 5 us >= 4.0): rise to rise 11 us, in 10..20
; START: SDA falls, SCL falls 5 us later (>= 4.0). Sr: SDA released at
; t = 2, SCL rises at 6, SDA falls 6 us after it (>= 4.7), SCL falls 5 us
; later. STOP: SDA low at t = 2, SCL rises at 6, SDA rises 5 us after
; (>= 4.0), then 6 us of bus-free time (>= 4.7) before the next START.
; SCL and SDA never change in the same cycle (a 1 us grid, each change on
; its own tick). The receiver never stretches SCL (KT27.17), so SCL is not
; read back. The receiver's ACK is not checked (it always ACKs, KT27.18).
;
; Limits: CLK_HZ from 20 MHz up (the static timing check needs >= 10 slots
; per us); N = 1..127 as the header allows; a stall of the host (empty inbox
; in the middle of a write, full outbox in a read) holds SCL low and
; stretches that clock past 20 us.
;
; Facts relied on (TASK.md): KT27.1, KT27.2, KT27.3, KT27.4, KT27.9,
; KT27.10, KT27.13 to KT27.16, KT27.17, KT27.18, KT27.19 to KT27.28, KT27.30
; (a read's offset write is followed by Sr, not P then S).

        .equ CLK_HZ, 60000000
        .equ US, (CLK_HZ + 999999) / 1000000   ; timer ticks per microsecond
        .assert CLK_HZ >= 20000000, "hdcp.s needs CLK_HZ >= 20 MHz"
        .equ SCL, 4
        .equ SDA, 5
        .equ ADDR_W, 0x74
        .equ ADDR_R, 0x75

start:
        od    SCL                 ; both open drain, released: bus idle
        od    SDA
        ldw   r7, US
next:
        pop   r3                  ; header H
        pop   r4                  ; offset
        sett  r7                  ; 1 us ticks, NOW = DEADLINE = 0
        clr   SDA                 ; START (>= 6 us after the last STOP)
        ldw   r0, ADDR_W << 8 | 0x80
        waitd 5
        clr   SCL                 ; START to SCL fall: 5 us
        call  byte                ; 0x74
        mov   r0, r4
        swap  r0
        ori   r0, 0x80
        call  byte                ; offset
        mov   r5, r3
        andi  r5, 0x7F            ; N
        cmpi  r3, 0x80
        bcc   rd                  ; H >= 0x80: read

wloop:  pop   r0                  ; next data byte (queued by the host at once)
        swap  r0
        ori   r0, 0x80            ; release SDA for the receiver's ACK
        call  byte
        djnz  r5, wloop
        jmp   stop

rd:     waitd 2
        set   SDA                 ; release before Sr
        waitd 4
        set   SCL
        waitd 6
        clr   SDA                 ; Sr: 6 us after SCL rose
        ldw   r0, ADDR_R << 8 | 0x80
        waitd 5
        clr   SCL                 ; Sr to SCL fall: 5 us
        call  byte                ; 0x75
rloop:  ldw   r0, 0xFF00          ; release SDA for 8 bits, ACK = 0
        cmpi  r5, 1
        bne   rack
        ori   r0, 0x80            ; last byte: NACK
rack:   call  byte
        shr   r1
        push  r1                  ; outbox takes r1[7:0]
        djnz  r5, rloop

stop:   waitd 2                   ; timing: after a read, the PUSH of its last byte comes before this; it blocks only if the host does not drain the outbox
        clr   SDA                 ; pull-down before P
        waitd 4
        set   SCL
        waitd 5
        set   SDA                 ; STOP: 5 us after SCL rose
        waitd 6                   ; bus free 6 us
        jmp   next

; byte: nine clocks. r0[15:7] = the nine SDA values (8 bits MSB first, then
; the ACK slot: 1 = release, 0 = pull low). Returns the nine sampled SDA
; values in r1[8:0]. Entered and left with SCL just pulled low (t = 0).
byte:   ldi   r2, 9
bit:    shl   r0                  ; C = next SDA value
        waitd 2                   ; timing: a POP of the next write byte or a PUSH of a read byte comes before this; they block only if the host falls behind (it queues every byte at once and drains the outbox)
        wrc   SDA
        waitd 4
        set   SCL
        waitd 3
        rdc   SDA
        rcl   r1
        waitd 2
        clr   SCL
        djnz  r2, bit
        ret
