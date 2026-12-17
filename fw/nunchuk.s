; nunchuk.s: Keyer as a Wii Nunchuk, an I2C target at address 0x52 (T2-15).
;
; What it does
;   Thread 0 is an I2C target (no clock stretching) at 7-bit address 0x52
;   (KT15.1). It finds a START (SDA falling while SCL is high, KT15.11),
;   shifts in the address byte MSB first on SCL rising (KT15.13, KT15.15)
;   and, for 0xA4 (write) or 0xA5 (read), acknowledges by pulling SDA low
;   through the ninth clock (KT15.14). Any other address is not
;   acknowledged and the transaction is ignored up to the next START
;   (KT15.16).
;   - Write to 0x52: every data byte is acknowledged and pushed to the
;     outbox unchanged (40 00 init, F0 55 / FB 00 init, 00 before a read:
;     KT15.5, KT15.7, KT15.8; no decryption, KT15.6). A STOP (SDA rising
;     while SCL is high) in place of a byte's first bit ends the write.
;   - Read of 0x52: sends inbox bytes, one popped per byte, MSB first
;     (KT15.2, KT15.4: the report bytes are the host's, sent as they are),
;     releases SDA for the controller's acknowledge, carries on after an
;     ACK and stops after a NACK (KT15.14). A report is 6 bytes because the
;     controller NACKs the sixth.
;   Every change of the SDA drive is made a few cycles after an SCL fall
;   (KT15.12), so SDA is valid well inside tVD;DAT / tVD;ACK (KT15.19).
;
; Pins
;   SDA = uio4 (pin 4), open-drain: pulled low only for a 0 data bit sent
;   or an ACK, released otherwise; never driven high (KT15.17).
;   SCL = uio5 (pin 5), input only; never driven, never stretched (KT15.22
;   unsupported, as TASK.md says the controller does not wait).
;   Both lines idle high (pull-ups); reset is not an edge.
;
; Host interface (thread 0 only; thread 1 is not used)
;   Inbox 0:  report bytes; each read of 0x52 pops one byte per byte it
;             sends (six for a six-byte read). An empty inbox sends 0xFF.
;             Transactions to other addresses pop nothing.
;   Outbox 0: every data byte written to 0x52, in order, nothing else
;             (PUSHNB: a byte is dropped if the host lets 16 pile up).
;
; Limits
;   - No repeated START (TASK.md: the controller sends none); a START is
;     only looked for between transactions.
;   - No clock stretching; the core keeps up by itself when CLK_HZ is at
;     least MIN_CLK_HZ (asserted below): the longest response, an SCL fall
;     to the SDA change, is RESP_CYC cycles and must fit in 0.9 us
;     (KT15.19); the longest run of instructions between an SCL rise and
;     the wait for the next SCL fall is SPAN_CYC cycles and must fit in the
;     SCL high time of Fast-mode (1.1 us, KT15.3 at 400 kHz, TASK.md).
;     Standard-mode (100 kHz, KT15.20, KT15.21) has longer phases.
;   - The firmware has no delay or timeout: every step waits on an SCL or
;     SDA edge, so it runs at any clock rate above MIN_CLK_HZ.
;
; Facts relied on: KT15.1, KT15.2, KT15.3, KT15.4, KT15.5, KT15.6, KT15.7,
;   KT15.8, KT15.11, KT15.12, KT15.13, KT15.14, KT15.15, KT15.16, KT15.17,
;   KT15.19, KT15.20, KT15.21, KT15.22.

        .equ CLK_HZ, 60000000
        .equ SDA, 4
        .equ SCL, 5
        .equ ADDR_W, 0x52 * 2          ; 0xA4
        .equ ADDR_R, 0x52 * 2 + 1      ; 0xA5

        ; Response: SCL fall on the pad, 2 cycles of synchroniser, up to 2
        ; cycles to the thread's next slot, the WTF slot, then the pin write
        ; in the next slot (visible one cycle after it): at most 8 cycles.
        .equ RESP_CYC, 8
        ; Longest stretch from an SCL rise (synchroniser and slot alignment,
        ; 4 cycles) to the start of the wait for the following SCL fall:
        ; the address byte's last bit, 9 slots (RDC .. WTF), 18 cycles.
        .equ SPAN_CYC, 4 + 18
        ; Fast-mode limits in ns: tVD 900 (KT15.19), SCL high 1100 (TASK.md).
        .equ MIN_CLK_HZ, RESP_CYC * 1000000000 / 900 + 1
        .assert CLK_HZ >= MIN_CLK_HZ, "CLK_HZ too low for tVD;DAT 0.9 us"
        .assert CLK_HZ >= SPAN_CYC * 1000000000 / 1100 + 1, "CLK_HZ too low for the 1.1 us SCL high time"

start:
        od      SDA                     ; SDA open-drain, released
        ; SCL is never written: it stays an input (OE = 0).

; ---------------------------------------------------------------- idle
; Wait for a START: an SDA fall seen while SCL is high. SDA falls with SCL
; low (data bits and the lead-in of a STOP of a transaction that is not
; ours) are ignored.
idle:
        wtf     SDA
        bp0     SCL, idle
        ; START. Shift in the address byte (8 bits on SCL rising).
        ldi     r2, 8
addr_bit:
        wtr     SCL
        rdc     SDA                     ; C = bit
        rcl     r1                      ; r1 = r1 << 1 | C
        djnz    r2, addr_bit
        andi    r1, 0xFF
        cmpi    r1, ADDR_W
        beq     ack_write
        cmpi    r1, ADDR_R
        beq     ack_read
        bra     idle                    ; not ours: no ACK, wait for a START

; ---------------------------------------------------------------- write
ack_write:
        wtf     SCL                     ; end of the R/W bit
        clr     SDA                     ; ACK
        wtf     SCL                     ; end of the ACK clock
        set     SDA                     ; release
wr_byte:
        wtr     SCL                     ; first bit, or a STOP's SCL rise
        rdc     SDA
        bcs     wr_first                ; a 1 cannot be the start of a STOP
wr_poll:                                ; SDA was low: data 0, or a STOP
        bp0     SCL, wr_first           ; SCL fell: it was a data 0 (C = 0)
        bp1     SDA, idle               ; SDA rose with SCL high: STOP
        bra     wr_poll
wr_first:
        rcl     r1                      ; C is still the sampled bit
        ldi     r2, 7
wr_bit:
        wtr     SCL
        rdc     SDA
        rcl     r1
        djnz    r2, wr_bit
        wtf     SCL                     ; end of bit 8
        clr     SDA                     ; ACK
        pushnb  r1                      ; data byte to the host
        wtf     SCL                     ; end of the ACK clock
        set     SDA                     ; release
        bra     wr_byte

; ---------------------------------------------------------------- read
ack_read:
        wtf     SCL                     ; end of the R/W bit
        clr     SDA                     ; ACK
rd_byte:
        ldi     r0, 0xFF                ; sent if the inbox is empty
        popnb   r0
        swap    r0                      ; byte in r0[15:8], MSB first
        ldi     r2, 8
rd_bit:
        shl     r0                      ; C = next bit
        wtf     SCL                     ; end of the previous clock
        wrc     SDA                     ; 0: pull low, 1: release
        djnz    r2, rd_bit
        wtf     SCL                     ; end of bit 8
        set     SDA                     ; release for the controller's ACK/NACK
        wtr     SCL
        rdc     SDA                     ; C = 1: NACK
        bcc     rd_byte                 ; ACK: next byte
        bra     idle                    ; NACK: a STOP follows
