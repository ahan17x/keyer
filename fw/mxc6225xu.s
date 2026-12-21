; mxc6225xu.s: Keyer plays a MEMSIC MXC6225XU two-axis accelerometer, an
; I2C slave at 7-bit address 0x15, to an outside I2C master (TASK T2-32).
;
; What it does. Watches the bus for START, STOP and repeated START (SDA
; changing while SCL is high) and receives bytes on SCL. The address byte
; 0x2A (0x15 write) or 0x2B (0x15 read) is ACKed; any other address is
; left unACKed and SDA stays released until the next START (or STOP).
; In a write, the first byte loads the register pointer, every byte is
; ACKed, a byte written at pointer 0x03 (DETECTION) goes to the outbox, and
; the pointer increments after every data byte. In a read, Keyer sends
; register[pointer] MSB first, pointer + 1 after each byte, while the
; master ACKs; after the master's NACK SDA stays released until STOP or
; START. Registers: 0x00 XOUT, 0x01 YOUT, 0x02 STATUS (host's sample);
; sending STATUS clears its bit 7 (INT) until the host's next sample. A
; read of pointer 0x03 or above sends 0x00 (the master never does it).
;
; Pins. SCL = ui3 (pin 11), input only: Keyer never stretches the clock.
; SDA = uio4 (pin 4), open drain (OD 4): pulled low or released, never
; driven high; released from reset. No other pin is used.
;
; Host interface (thread 0 only). Inbox: samples of three bytes XOUT,
; YOUT, STATUS; all three replace registers 0x00 to 0x02 together once the
; third has arrived (the inbox is read only while the bus is idle, between
; a STOP and the next START). Outbox: each byte the master writes to
; DETECTION (0x03), in order, nothing else.
;
; Timing. Keyer changes its SDA drive only after it has seen an SCL fall,
; a few slots later (at most RESP_SLOTS slots after the fall reaches the
; pin level, see the .assert below), and never while SCL is high. No timer
; is used: the master's SCL paces every bit, so the program does not
; depend on CLK_HZ beyond the .assert that the response fits in
; tVD;DAT = 3.45 us.
;
; Limits. Standard mode (100 kHz) as TASK.md states; the polling loops
; need SCL high and low phases of at least about 20 core cycles and an
; SDA change at least 8 cycles after an SCL fall. One sample in the inbox
; at a time while the bus is idle (it is read during idle only). Reads of
; pointer 0x03 and above send 0x00; writes to pointers other than 0x03 are
; ACKed and dropped. No general call, no 10-bit addresses.
;
; TASK.md facts relied on: KT32.1, KT32.2 (100 kHz bit timing), KT32.3
; (3.45 us data valid time), KT32.4 (address 0x15), KT32.5 (bus rules),
; KT32.6 (no clock stretching), KT32.7 (pointer auto-increment), KT32.8
; (read with repeated START, NACK on the last byte), KT32.9, KT32.10
; (register map and bits), KT32.11 (INT cleared by reading STATUS),
; KT32.12 (writes only to 0x03), KT32.13 (reads only after a repeated START).
;
; Registers: r1 XOUT, r2 YOUT, r3 STATUS, r4 pointer, r5 received byte,
; r6 bit count, r0 byte to send, r7 scratch.

        .equ    CLK_HZ, 60000000
        .equ    SDA, 4                  ; uio4
        .equ    SCL, 11                 ; ui3
        .equ    ADDR_W, 0x2A            ; 0x15 << 1 | 0
        .equ    ADDR_R, 0x2B            ; 0x15 << 1 | 1
        .equ    REG_DET, 0x03
        ; Worst case from an SCL fall on the pad to Keyer's SDA change:
        ; 2 cycles of synchroniser, up to RESP_SLOTS slots of 2 cycles.
        .equ    RESP_SLOTS, 16
        .equ    TVD_CYC, CLK_HZ * 345 / 100000000      ; 3.45 us in cycles
        .assert 2 + 2 * RESP_SLOTS < TVD_CYC, "SDA response does not fit in tVD;DAT at this clock"

reset:  od      SDA                     ; open drain, released
        wt1     SDA                     ; bus idle: both lines high
        wt1     SCL

; ---- idle: bus free; take samples, wait for START
idle:   bfne    sample
        bp1     SDA, idle
        bp0     SCL, idle               ; SDA low with SCL high: START
start:  wt0     SCL                     ; the master's first SCL fall
        call    rxbyte                  ; address and R/W
        cmpi    r5, ADDR_W
        beq     waddr
        cmpi    r5, ADDR_R
        beq     raddr
; not ours (or after a NACK): SDA released, watch for STOP or START only
skip:   call    rxbyte
        bra     skip

sample: pop     r0
        pop     r7
        pop     r5
        mov     r1, r0
        mov     r2, r7
        mov     r3, r5
        bra     idle

; ---- write: pointer, then data bytes, every byte ACKed
waddr:  clr     SDA                     ; ACK the address
        call    ackend
        call    rxbyte                  ; register pointer
        clr     SDA                     ; ACK
        mov     r4, r5
        call    ackend
wloop:  call    rxbyte                  ; data byte (or STOP / repeated START)
        clr     SDA                     ; ACK
        cmpi    r4, REG_DET
        bne     wnext
        pushnb  r5                      ; DETECTION byte to the host
wnext:  inc     r4
        call    ackend
        bra     wloop

; ---- read: send registers from the pointer while the master ACKs
raddr:  clr     SDA                     ; ACK the address
        wt1     SCL                     ; ninth clock high
rnext:  cmpi    r4, 1                   ; r0 = register[r4]; flags kept by MOV for C
        mov     r0, r1
        bcs     rhave                   ; pointer 0
        cmpi    r4, 2
        mov     r0, r2
        bcs     rhave                   ; pointer 1
        mov     r0, r3
        cmpi    r4, 2
        beq     rstat
        ldi     r0, 0                   ; pointer 3 and above
        bra     rhave
rstat:  andi    r3, 0x7F                ; reading STATUS clears INT
rhave:  inc     r4
        swap    r0                      ; byte in bits 15:8 for SHL
        ldi     r6, 8
        wt0     SCL                     ; SCL fall: drive bit 7
txbit:  shl     r0
        wrc     SDA                     ; release for 1, pull low for 0
        wt1     SCL
        wt0     SCL
        djnz    r6, txbit
        set     SDA                     ; release for the master's ACK/NACK
        wt1     SCL
        bp0     SDA, rnext              ; ACK: send the next register
        bra     skip                    ; NACK: released until STOP / START

; ---- ninth clock of a byte Keyer ACKs: SDA is already low
ackend: wt1     SCL
        wt0     SCL
        set     SDA                     ; release after the ACK clock
        ret

; ---- receive 8 bits into r5; called with SCL low. Returns at the SCL fall
; after bit 0. A STOP goes to idle, a (repeated) START to start.
rxbyte: ldi     r6, 8
        ldi     r5, 0
rxbit:  wt1     SCL
        add     r5, r5
        bp1     SDA, rx1
rx0:    bp0     SCL, rxfell             ; sampled 0: SDA rising now is STOP
        bp1     SDA, rxstop
        bra     rx0
rx1:    inc     r5
rx1l:   bp0     SCL, rxfell             ; sampled 1: SDA falling now is START
        bp0     SDA, rxstrt
        bra     rx1l
rxfell: djnz    r6, rxbit
        ret
rxstop: jmp     idle
rxstrt: jmp     start
