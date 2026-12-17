; atsha204a.s: Keyer as the I2C host of a Microchip ATSHA204A (TASK T2-31).
;
; What it does, per message: wake the device (START, address byte 0x00, the
; ACK slot, STOP), wait tWHI, read the 4-byte wake block (0xC9), send one
; command packet (0xC8, word address 0x03, count = L + 3, the L packet bytes,
; CRC-16 low then high), wait W ms, read the response block (0xC9, count
; byte, count - 1 more bytes), check its CRC, then end with 0xC8 and the word
; address E (0x01 sleep, 0x02 idle). Exactly five START ... STOP transfers,
; no repeated START, no polling, ACKs from the device are not checked.
;
; Pins: SDA = uio4, SCL = uio5, both open drain (OD); the lines are only
; pulled low or released, never driven high. Neither is pulled low before
; the first START. The device never stretches SCL, so SCL is not read back.
;
; Host interface (thread 0 only):
;   inbox per message: L, W, E, then the L packet bytes
;     (opcode, param1, param2 low, param2 high, data...)
;     L = 4..81, W = execution wait in ms 0..255, E = 0x01 or 0x02.
;   outbox per message: the 4 wake-block bytes as read, the N response bytes
;     as read (N = the count byte), then the verdict: 0x00 if the response
;     CRC is right, 0x01 if not. The verdict is pushed after the 5th STOP.
;   Messages are handled one after another, forever.
;
; Bus timing (all from CLK_HZ): a quarter bit QTR = ceil(CLK_HZ / 380000)
; cycles (158 at 60 MHz, 132 at 50 MHz, 32 at 12 MHz). Each bit is SCL low
; 2 QTR, high 2 QTR (about 95 kHz); SDA changes 1 QTR after SCL falls and
; 1 QTR before it rises; reads sample SDA 1 QTR after SCL rises. Every byte
; and every START, ACK and STOP restarts the timer (SETT) while SCL is low,
; so the CRC, inbox POPs and outbox PUSHes happen with SCL held low (SCL low
; has no maximum). START: SDA fall to SCL fall 2 QTR; STOP: SCL rise to SDA
; rise 2 QTR, then 2 QTR more before returning, and a START waits 1 QTR
; first (bus free >= 3 QTR). Long waits use a 100 us tick T100 =
; ceil(CLK_HZ / 10000): tWHI wait 26 ticks (2.6 ms), W wait W x 10 ticks.
;
; Limits: CLK_HZ from 4 MHz (QTR >= 11 cycles keeps every bit loop on
; time) to 655 MHz (16-bit timer period). The response count byte is taken
; as given (TASK says 4..35); count 0 or 1 reads only the count byte.
; No RAM: the command bytes are streamed from the inbox and the answer
; bytes pushed to the outbox as they are read (a full outbox or an empty
; inbox holds SCL low until the host catches up).
;
; TASK.md facts relied on: KT31.1, KT31.3, KT31.4 (command packet: 0xC8,
; word address 0x03, count, packet, CRC); KT31.2 (CRC-16 poly 0x8005, init
; 0, LSB-first input, low byte first); KT31.6 (address 0x64, 0xC8/0xC9);
; KT31.7 (wake: address byte 0x00, tWLO >= 60 us, tWHI >= 2.5 ms); KT31.8
; (wake block 04 11 33 43); KT31.9 (busy for W ms, no ACK of address);
; KT31.10 (execution up to 69 ms); KT31.12, KT31.13 (sleep 0x01 / idle 0x02
; word address); KT31.14, KT31.15 (SCL up to 1 MHz, data 0.3 us after SCL
; falls); KT31.16 (count <= 84); KT31.18 (answer count 4..35); KT31.20-26
; (UM10204 Standard-mode timing, START/STOP, ACK = SDA low, NACK last read
; byte, SCL low has no maximum); KT31.27, KT31.28 (no polling); KT31.30
; (wake as a whole address byte).

        .equ    CLK_HZ, 60000000
        .equ    SDA, 4
        .equ    SCL, 5
        .equ    QTR, (CLK_HZ + 379999) / 380000     ; quarter SCL period, cycles
        .equ    T100, (CLK_HZ + 9999) / 10000       ; 100 us tick, cycles
        .equ    TWHI, 26                            ; tWHI wait, 100 us ticks (>= 2.5 ms)
        .assert QTR >= 11, "CLK_HZ too low: a bit loop does not fit a quarter"
        .assert T100 <= 65535, "CLK_HZ too high for the 16-bit timer"

; registers: r7 = QTR (constant), r6 = CRC, r5 = E << 8 | W (later E << 8 |
; CRC error flag), r4 = byte, r3 = bit count, r2 = byte count, r1 = L /
; bytes left, r0 = scratch.

reset:  od      SDA
        od      SCL
        ldw     r7, QTR

msg:    pop     r1                  ; L
        pop     r5                  ; W
        pop     r0                  ; E
        swap    r0
        or      r5, r0              ; r5 = E << 8 | W

; 1. wake: START, 0x00, ACK slot (left high), STOP
        call    start
        ldi     r4, 0x00
        call    txbyte
        call    stop

; 2. tWHI, then read the wake block
        ldw     r0, T100
        sett    r0
        waitd   TWHI
        call    start
        ldi     r4, 0xC9
        call    txbyte
        ldi     r2, 4
wkb:    call    rxbyte
        push    r4
        cmpi    r2, 2               ; C = 1 on the last byte: NACK
        call    rxack
        djnz    r2, wkb
        call    stop

; 3. command: 0xC8, 0x03, count, packet, CRC low, CRC high
        call    start
        ldi     r4, 0xC8
        call    txbyte
        ldi     r4, 0x03
        call    txbyte
        mov     r4, r1
        addi    r4, 3               ; count = L + 3
        ldi     r6, 0
        call    crcupd
        call    txbyte
cmdb:   pop     r4
        call    crcupd
        call    txbyte
        djnz    r1, cmdb
        mov     r4, r6
        andi    r4, 0xFF
        call    txbyte              ; CRC low
        mov     r4, r6
        swap    r4
        andi    r4, 0xFF
        call    txbyte              ; CRC high
        call    stop

; 4. wait W ms, then read the response block
        ldw     r0, T100
        sett    r0
        mov     r2, r5
        andi    r2, 0xFF
        beq     wdone
wms:    waitd   10                  ; 1 ms
        djnz    r2, wms
wdone:  call    start
        ldi     r4, 0xC9
        call    txbyte
        swap    r5
        andi    r5, 0xFF
        swap    r5                  ; r5 = E << 8, error flag 0
        ldi     r6, 0
        call    rxbyte              ; count
        mov     r1, r4              ; bytes left, this one included
rsp:    push    r4
        cmpi    r1, 3
        bcc     rcrc                ; not one of the last two: into the CRC
        mov     r0, r6
        cmpi    r1, 2
        beq     rlo
        swap    r0
rlo:    xor     r0, r4
        andi    r0, 0xFF
        beq     rack
        ori     r5, 1               ; CRC byte differs
        bra     rack
rcrc:   call    crcupd
rack:   cmpi    r1, 2               ; C = 1 on the last byte: NACK
        call    rxack
        bcs     rend
        dec     r1
        call    rxbyte
        bra     rsp
rend:   call    stop

; 5. end: 0xC8, E; verdict after the STOP
        call    start
        ldi     r4, 0xC8
        call    txbyte
        mov     r4, r5
        swap    r4
        andi    r4, 0xFF
        call    txbyte
        call    stop
        andi    r5, 1
        push    r5
        jmp     msg

; ---------------------------------------------------------------- routines
; Each starts with SCL low (or the bus idle, for start) and restarts the
; quarter-bit timer, so the time spent before the call only lengthens SCL low.

; START from an idle bus: SDA falls, 2 QTR, SCL falls.
start:  sett    r7
        waitd   1
        clr     SDA
        waitd   2
        clr     SCL
        ret

; STOP from SCL low: SDA low, SCL up, 2 QTR, SDA up, 2 QTR of bus free.
stop:   sett    r7
        waitd   1
        clr     SDA
        waitd   1
        set     SCL
        waitd   2
        set     SDA
        waitd   2
        ret

; Send r4[7:0] MSB first, then clock the ACK slot with SDA released (the
; ACK is not checked). Uses r3, r4.
txbyte: sett    r7
        swap    r4
        ldi     r3, 8
txb:    waitd   1
        shl     r4
        wrc     SDA
        waitd   1
        set     SCL
        waitd   2
        clr     SCL
        djnz    r3, txb
        waitd   1
        set     SDA
        waitd   1
        set     SCL
        waitd   2
        clr     SCL
        ret

; Read 8 bits MSB first into r4 (0..255), SDA released; ends with SCL low
; before the ACK slot. Uses r3, r4.
rxbyte: sett    r7
        ldi     r3, 8
        waitd   1
        set     SDA
rxb:    waitd   1
        set     SCL
        waitd   1
        rdc     SDA
        rcl     r4
        waitd   1
        clr     SCL
        waitd   1
        djnz    r3, rxb
        andi    r4, 0xFF
        ret

; Clock the ACK slot of a read byte: C = 0 ACK (SDA low), C = 1 NACK.
; Leaves C unchanged.
rxack:  sett    r7
        waitd   1
        wrc     SDA
        waitd   1
        set     SCL
        waitd   2
        clr     SCL
        ret

; CRC-16 (poly 0x8005, init 0, bits from the LSB) of r4[7:0] into r6.
; Bit-reversing the byte into the high half gives the MSB-first register
; update. Keeps r4; uses r0, r3.
crcupd: mov     r0, r4
        rev8    r0
        swap    r0
        xor     r6, r0
        ldw     r0, 0x8005
        ldi     r3, 8
crcb:   shl     r6
        bcc     crcn
        xor     r6, r0
crcn:   djnz    r3, crcb
        ret
