; pca9571.s: Keyer as an NXP PCA9571 I2C 8-bit output expander (TASK T2-20).
;
; What it does. An I2C slave at the fixed 7-bit address 0x25 (KT20.1) with
; one 8-bit output register, 0xFF after reset (KT20.4). Address byte 0x4A
; (write): ACK it, then ACK every data byte, which becomes the register and
; is pushed to the outbox. Address byte 0x4B (read): ACK it, then send the
; register MSB first; after each byte SDA is released for the master's ninth
; clock: ACK sends the register again, NACK stops. Any other address byte:
; no ACK, and SDA untouched until the next START or Sr (KT20.2, KT20.3,
; KT20.5, KT20.12). START, Sr and STOP are recognised in any bit a master
; sends (SDA changing while SCL is high, KT20.6, KT20.7); a STOP or Sr ends
; the transfer, and after a Sr a new address byte follows.
;
; Pins. SCL = uio4 (input only: never written, no clock stretching, KT20.8).
; SDA = uio5, open-drain (OD 5): only pulled low or released, never driven
; high (KT20.9). Nothing touches SDA before the first START.
;
; Host interface. Thread 0 only. Inbox: unused. Outbox: one byte per data
; byte written to 0x25, the new register value, in order (PUSHNB, so a full
; outbox never holds up the bus; the host must drain it, 16 entries).
;
; Timing. No timer and no WAITD: the thread follows SCL with level waits and
; polling loops of at most 3 slots, and changes the SDA drive only in the
; few slots after it sees SCL low (KT20.6: tVD;DAT and tVD;ACK <= 3.45 us).
; The worst path from the SCL fall on the pad to the new SDA drive is
; FALL_TO_SDA_CYC core cycles (2 synchroniser cycles, up to 3 slots until
; the poll sees the level, then up to 8 slots of instructions), asserted
; below to be within 3.45 us at CLK_HZ. Data set-up (250 ns) follows from
; the master's SCL low time (>= 4.7 us).
;
; Limits. Standard-mode only (fSCL <= 100 kHz, KT20.10, KT20.11); needs SCL
; high and low phases of at least 16 core cycles each so the polls see
; them. General Call (0x00, software reset) and Device ID (0x7C) are not
; implemented (KT20.13: not judged, they get no ACK). No bus-error recovery
; beyond: any START or Sr restarts address reception, any STOP goes idle.
;
; Facts relied on: KT20.1 (address 0x25, bytes 0x4A/0x4B), KT20.2-KT20.5,
; KT20.12 (behaviour), KT20.4 (0xFF at reset), KT20.6 (timing, tVD 3.45 us),
; KT20.7 (byte and ACK format), KT20.8 (no stretching), KT20.9 (SDA sink
; only), KT20.10, KT20.11 (Standard-mode), KT20.13 (GC/ID not judged),
; KT20.14 (decoder's read check against the last write, FF at start).
;
; Registers: r0 byte being received / sent (sent byte in bits 15:8),
; r1 the output register, r2 bit counter.

        .equ CLK_HZ, 60000000
        .equ SCL, 4
        .equ SDA, 5
        .equ ADDR_W, 0x25 << 1          ; 0x4A
        .equ ADDR_R, (0x25 << 1) | 1    ; 0x4B

        ; tVD;DAT / tVD;ACK = 3.45 us in core cycles, rounded down
        .equ TVD_CYC, CLK_HZ / 1000000 * 345 / 100
        ; worst case from SCL falling on the pad to the new SDA drive:
        ; 2 (synchroniser) + 2 * 3 (poll loop) + 2 * 8 (instructions) + 1 (slot phase)
        .equ FALL_TO_SDA_CYC, 2 + 2 * 3 + 2 * 8 + 1
        .assert FALL_TO_SDA_CYC <= TVD_CYC, "SDA reaction exceeds tVD at this CLK_HZ"
        ; each SCL phase (>= 4.0 us high, >= 4.7 us low) must last a few polls
        .assert CLK_HZ / 1000000 * 4 >= 16, "SCL high phase too short to poll at this CLK_HZ"

        .org 0
reset:
        od      SDA                     ; open-drain, released (no pad change from reset)
        ldi     r1, 0xFF                ; register after reset (KT20.4)

; Idle: off the bus. Wait for a START or Sr: SDA falling while SCL is high.
idle:
        wt1     SDA
        wt0     SDA
        bp0     SCL, idle               ; SDA fell with SCL low: a data change, not a START

; START or Sr seen (SCL still high). Receive the address byte.
start:
        wt0     SCL                     ; end of the START hold
        call    rxbyte
        cmpi    r0, ADDR_W
        beq     wr_addr
        cmpi    r0, ADDR_R
        beq     rd_addr
        bra     idle                    ; not ours: no ACK, stay off SDA

; rxbyte: receive 8 bits from the master into r0 (SCL is low on entry).
; Returns after the SCL fall that ends bit 0. SDA rising while SCL is high
; (STOP) jumps to idle; SDA falling while SCL is high (START, Sr) jumps to start.
rxbyte:
        ldi     r2, 8
rx_bit:
        wt1     SCL
        bp1     SDA, rx_one
        shl     r0                      ; bit 0
rx_lo:
        bp0     SCL, rx_next
        bp1     SDA, idle               ; STOP
        bra     rx_lo
rx_one:
        shl     r0
        ori     r0, 1                   ; bit 1
rx_hi:
        bp0     SCL, rx_next
        bp0     SDA, start              ; START / Sr
        bra     rx_hi
rx_next:
        djnz    r2, rx_bit
        andi    r0, 0xFF
        ret

; Write: ACK the address, then each data byte becomes the register.
wr_addr:
        clr     SDA                     ; ACK
        wt1     SCL
        wt0     SCL
        set     SDA                     ; release after the ninth clock
wr_loop:
        call    rxbyte                  ; leaves to start / idle on Sr / STOP
        clr     SDA                     ; ACK
        mov     r1, r0                  ; the new register value
        pushnb  r0                      ; to the host
        wt1     SCL
        wt0     SCL
        set     SDA
        bra     wr_loop

; Read: ACK the address, then send the register until the master NACKs.
rd_addr:
        clr     SDA                     ; ACK
        wt1     SCL
        wt0     SCL
rd_byte:
        mov     r0, r1
        swap    r0                      ; register in bits 15:8
        ldi     r2, 8
rd_bit:
        shl     r0                      ; C = next bit, MSB first
        wrc     SDA                     ; 0: pull low, 1: release
        wt1     SCL
        wt0     SCL
        djnz    r2, rd_bit
        set     SDA                     ; release for the master's ACK/NACK
        wt1     SCL
        bp0     SDA, rd_ack
        bra     idle                    ; NACK: stop sending; a STOP or Sr follows
rd_ack:
        wt0     SCL
        bra     rd_byte                 ; ACK: send the register again
