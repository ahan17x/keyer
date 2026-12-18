; ds1307.s: Keyer as a DS1307 real-time clock, I2C target at address 0x68
; (T2-56, tier 2). Thread 0 only.
;
; What it does. Bit-banged I2C target, standard mode. It follows START,
; repeated START and STOP (KT56.7) on every SCL high phase of a received
; byte, receives the address byte after each START or Sr and ACKs D0h and
; D1h only (KT56.1, KT56.9); any other address leaves SDA untouched until
; the next START. After D0h every following byte (the register pointer,
; then data) is ACKed and pushed to the outbox (KT56.3). After D1h it sends
; inbox bytes MSB first (a 0 bit pulls SDA low, a 1 bit releases it),
; releases SDA for the ninth clock and reads the controller's ACK or NACK
; at SCL's rise: ACK sends the next byte, NACK leaves SDA released and
; waits for the next START (KT56.4, KT56.5, KT56.8). The registers (KT56.6)
; are the host's: it supplies what is read and receives what is written.
;
; Pins. SCL = uio4 (pin 4), input only, never written but for the OD mode
; set at reset (KT56.10, no clock stretching). SDA = uio5 (pin 5),
; open-drain: pulled low or released, never driven high. Both are put in
; OD mode at reset; OD releases, so the setup makes no edge.
;
; Host interface (thread 0). Inbox: the bytes the controller reads, in
; order; one is popped only when it is about to be sent (after the ACK of
; D1h for the first byte of a read, after the controller's ACK of the byte
; before for later ones; none after a NACK). Outbox: every byte written to
; 0x68 after D0h, in order (the pointer, then the data bytes, a read's
; pointer too), pushed during that byte's ACK clock.
;
; Timing (KT56.2, KT56.8, KT56.11, KT56.12). SCL paces everything: no
; timer, no WAITD, no time constant, so nothing depends on CLK_HZ. Every
; change of the SDA drive is made a few slots after a falling SCL edge is
; observed (under 0.5 us at 50 MHz, within tVD;DAT/tVD;ACK = 3.45 us) and
; held until the next fall. Data is sampled one slot after SCL's rise is
; observed.
;
; Limits. Standard mode (SCL up to 100 kHz, KT56.2); a START or STOP is
; seen only while the target is idle or receiving (not while it sends a
; read byte or holds an ACK; KT56.4/KT56.5 put none there). The outbox
; push blocks if the outbox is full (16 bytes): the host must drain it.
; Registers r0-r3 used. 52 words at any CLK_HZ (60 and 50 MHz judged).
;
; TASK.md fact ids relied on: KT56.1, KT56.2, KT56.3, KT56.4, KT56.5,
; KT56.6, KT56.7, KT56.8, KT56.9, KT56.10, KT56.11, KT56.12.

        .equ CLK_HZ, 60000000
        .equ SCL, 4
        .equ SDA, 5

reset:  od    SCL               ; open drain; released (it already was)
        od    SDA

; ---- idle: wait for START (SDA falls while SCL is high)
idle:   wtf   SDA
        bp0   SCL, idle         ; SCL low: a data change, not a START

; ---- START or Sr: receive the address byte
got_start:
        call  rx_byte           ; r0 = byte; START and STOP leave rx_byte
        mov   r3, r0
        andi  r3, 0xFE
        cmpi  r3, 0xD0
        bne   idle              ; not ours: hands off SDA until next START
        clr   SDA               ; ACK the address (SCL has just fallen)
        andi  r0, 1
        bne   rd_addr           ; D1h: read

; ---- write: ACK clock of the address, then receive bytes
wr_ack: wt1   SCL               ; ninth clock rises
        wt0   SCL               ; ... and falls
        set   SDA               ; release the ACK
        call  rx_byte           ; START -> got_start, STOP -> idle
        clr   SDA               ; ACK the byte
        push  r0                ; to the host
        bra   wr_ack

; ---- read: ACK clock of D1h, then send inbox bytes
rd_addr:
        wt1   SCL               ; ninth clock rises
        wt0   SCL               ; ... and falls: the ACK is done
rd_byte:
        pop   r2                ; the byte to send
        swap  r2                ; byte in bits 15:8
        ldi   r1, 8
rd_bit: shl   r2                ; C = next bit, MSB first
        wrc   SDA               ; 0 pulls low, 1 releases
        wt1   SCL
        wt0   SCL
        djnz  r1, rd_bit
        set   SDA               ; release for the ACK clock
        wt1   SCL
        bp1   SDA, rx_stop      ; NACK: stay released, STOP follows
        wt0   SCL
        bra   rd_byte           ; ACK: next byte

; ---- rx_byte: receive 8 bits MSB first into r0 and return with SCL just
; fallen after the eighth bit. While SCL is high after each sample, SDA is
; watched: a fall is START/Sr (-> got_start), a rise is STOP (-> idle).
rx_byte:
        ldi   r0, 0
        ldi   r1, 8
rx_bit: wt0   SCL
        wt1   SCL
        rdc   SDA               ; C = the bit, sampled once
        bcs   rx_one
        rcl   r0                ; shift in the 0
rx_lo:  bp0   SCL, rx_next      ; sampled 0: watch for a rise (STOP)
        bp1   SDA, rx_stop
        bra   rx_lo
rx_one: rcl   r0                ; shift in the 1
rx_hi:  bp0   SCL, rx_next      ; sampled 1: watch for a fall (START, Sr)
        bp0   SDA, rx_start
        bra   rx_hi
rx_next:
        djnz  r1, rx_bit
        ret
rx_stop:
        bra   idle              ; STOP: the transaction is over
rx_start:
        bra   got_start         ; START or Sr: a new address byte follows
