; sdcard_spi_m3.s: SD card host in SPI mode, every bus byte through the
; serializer's mode 3 (SPI master). Task T7 (mode 3), TASK.md.
;
; What it does. Thread 0 powers the card up (10 bytes of 0xFF with CS high
; at the identification clock, KT7.14), then runs one transaction per
; command record from the host: CS low, the 6-byte command token with its
; CRC7 (KT7.3, KT7.4), 0xFF bytes until a byte reads below 0x80 (R1,
; KT7.6, KT7.12; given up after 16 bytes, and the last byte read, bit 7 set, is
; reported as R1), and for a
; write (CMD24, R1 = 0x00) one 0xFF byte (NWR), the start token 0xFE, the n
; data bytes, their CRC16 (KT7.7 to KT7.10), one 0xFF byte that reads the
; data response, and 0xFF bytes while the card holds MISO at 0x00 (busy;
; given up after 255 bytes). Every transaction ends with one more 0xFF byte
; after the last reply (KT7.15), SERWT, then CS high (KT7.2, KT7.16).
; Clocks (KT7.13): everything up to and including the first transaction
; whose R1 has bit 0 clear runs at T_INIT; every later one at T_DATA. The
; decision is taken from R1 bit 0 alone, so a card that is already out of
; idle (no CMD0) works too.
;
; Pins (bench set). CS_n uo5 (pin 21), firmware `set`/`clr`. SCK uio4,
; MOSI uio5, MISO ui5: serializer mode 3, pin set k = 2, SPI mode 0
; (cpol 0, cpha 0), MSB first (KT7.11), receiver on: SERCFG 0xB3. Before
; the first clock: SCK driven low, MOSI driven high (push-pull), then
; T_INIT later CS high; from the first SCK rise on only the serializer
; moves SCK and MOSI, and SERCFG is executed once, before any frame.
;
; Host interface (thread 0). Inbox, one record per command: byte 0 =
; command index (bits 5:0), bit 7 set for a write (CMD24 with data); the
; 4-byte argument, most significant byte first; for a write then n (1 to 8)
; and the n data bytes (block length set to n by an earlier CMD16). Bytes
; are taken from the inbox while the transaction runs (the frame pauses
; with SCK low between bytes when the inbox is late). Outbox: the R1 of
; every command; for a write whose R1 is 0x00 also the data response token
; AND 0x1F (0x05 = accepted, KT7.9). A write whose R1 is not 0x00 sends no
; data block; its n data bytes are taken from the inbox and dropped.
;
; Timing. T = (CLK_HZ + 2*SCK_HZ - 1) / (2*SCK_HZ), T_INIT the same with
; SCK_INIT_HZ; SCK = CLK_HZ / (2 T). At 60 MHz: T_INIT 120 (250 kHz),
; T_DATA 2 (15 MHz); at 50 MHz: T_INIT 100 (250 kHz), T_DATA 2 (12.5 MHz).
; SCK_HZ 15 MHz is the fastest that keeps T >= 2 = D at both clocks
; (T = 1 would be 30 or 25 MHz with a MISO window of 1 cycle).
; MISO (KT7m3.1 to KT7m3.4): every SCK low phase is T cycles and T must be
; at least D = ceil((14 + 10) ns x CLK_HZ) in the data phase and
; ceil(60 ns x CLK_HZ) at T_INIT; the .asserts below refuse a clock that
; breaks this, an identification clock outside 100 to 400 kHz (fOD) and a
; data clock above 25 MHz (fPP). CS falls at least T + 2 cycles before the
; first SCK rise of a transaction (SERTX after the CLR, the start tick,
; then a half period) and rises at least T after the last SCK fall (SERWT
; completes at the tick that ends the frame's tail).
;
; Limits. Tile 0 only (mode 3 needs a 512-word tile). One thread (T0);
; T1 is not used. No RAM: data bytes go out as they are popped. n is taken
; as given (1 to 8 in TASK.md; any 1 to 255 works). The wait for R1 is 16
; bytes (NCR is 1 to 8), the busy wait 255 bytes (busy is 1 to 4).
;
; Facts relied on (TASK.md): KT7.1, KT7.2, KT7.3, KT7.4, KT7.6, KT7.7 to
; KT7.10, KT7.11, KT7.12, KT7.13, KT7.14, KT7.15, KT7.16, KT7m3.1 to
; KT7m3.4.

        .equ CLK_HZ, 60000000
        .equ SCK_INIT_HZ, 250000
        .equ SCK_HZ, 15000000

        .equ T_INIT, (CLK_HZ + 2*SCK_INIT_HZ - 1) / (2*SCK_INIT_HZ)
        .equ T_DATA, (CLK_HZ + 2*SCK_HZ - 1) / (2*SCK_HZ)
        .equ D_DATA, (24*CLK_HZ + 999999999) / 1000000000   ; 14 ns card + 10 ns pads
        .equ D_INIT, (60*CLK_HZ + 999999999) / 1000000000   ; 50 ns card + 10 ns pads

        .assert T_INIT >= 1, "identification clock too fast for this CLK_HZ"
        .assert T_DATA >= 1, "data clock too fast for this CLK_HZ"
        .assert T_INIT <= 65535, "T_INIT does not fit the timer"
        .assert T_DATA <= 65535, "T_DATA does not fit the timer"
        .assert CLK_HZ >= 200000*T_INIT, "identification SCK below 100 kHz (fOD)"
        .assert CLK_HZ <= 800000*T_INIT, "identification SCK above 400 kHz (fOD)"
        .assert CLK_HZ <= 50000000*T_DATA, "data SCK above 25 MHz (fPP)"
        .assert T_INIT >= D_INIT, "T_INIT below the card's MISO delay while idle (KT7m3)"
        .assert T_DATA >= D_DATA, "T_DATA below the card's MISO delay (KT7m3)"

        .equ CS, uo5            ; pin 21, firmware driven
        .equ SCK, uio4          ; pin 4, serializer pin set k = 2
        .equ MOSI, uio5         ; pin 5
        .equ SERCFG_SPI, 0xB3   ; k = 2, MSB first, rxen, cpha 0, cpol 0, mode 3
        .equ POLY7, 0x1200      ; x^7 + x^3 + 1, register kept in bits 15:9
        .equ POLY16, 0x1021     ; x^16 + x^12 + x^5 + 1

; registers: r0 byte out / in, r1 CRC, r2 polynomial, r3 bit count,
; r4 1 while in the identification phase, r5 counts, r6 command byte,
; r7 R1 of this command

reset:  clr   SCK               ; SCK low, then MOSI high, both push-pull
        oen   SCK
        set   MOSI
        oen   MOSI
        ldw   r7, T_INIT
        sett  r7                ; identification clock for the serializer
        waitd 1                 ; T_INIT after SCK went low
        set   CS                ; CS high from here; first SCK rise >= T_INIT later
        ldi   r0, SERCFG_SPI
        sercfg r0               ; once: no frame is moving
        ldi   r4, 1
        ldi   r5, 10            ; >= 74 clocks with CS and MOSI high (KT7.14)
pwrup:  call  xff
        djnz  r5, pwrup
        serwt

; ---- one transaction per command record
next:   pop   r6                ; command byte
        clr   CS                ; SCK is low, >= T after its last fall
        ldi   r1, 0
        ldw   r2, POLY7
        mov   r0, r6
        andi  r0, 0x3F
        ori   r0, 0x40          ; start bit 0, transmission bit 1, index
        call  txcrc
        ldi   r5, 4             ; argument, most significant byte first
arg:    pop   r0
        call  txcrc
        djnz  r5, arg
        mov   r0, r1
        swap  r0                ; CRC7 << 1 in bits 7:1, bits 15:8 = 0
        ori   r0, 1             ; end bit
        call  xfer
        ldi   r5, 16            ; NCR is 1 to 8 bytes
r1wait: call  xff
        cmpi  r0, 0x80
        bcs   gotr1             ; below 0x80: R1
        djnz  r5, r1wait
gotr1:  mov   r7, r0
        push  r7
        mov   r0, r6
        andi  r0, 0x80
        beq   finish            ; not a write
        pop   r5                ; n
        cmpi  r7, 0
        beq   wdata
drop:   pop   r0                ; R1 not 0x00: no data block, drop the bytes
        djnz  r5, drop
        bra   finish
wdata:  call  xff               ; NWR
        ldi   r0, 0xFE          ; start block token
        call  xfer
        ldi   r1, 0
        ldw   r2, POLY16
wbyte:  pop   r0
        call  txcrc
        djnz  r5, wbyte
        mov   r0, r1
        swap  r0
        andi  r0, 0xFF          ; CRC16 high byte
        call  xfer
        mov   r0, r1
        andi  r0, 0xFF          ; CRC16 low byte
        call  xfer
        call  xff               ; data response xxx0sss1
        andi  r0, 0x1F
        push  r0
        ldi   r5, 255
busy:   call  xff               ; 0x00 while the card is busy
        cmpi  r0, 0
        bne   finish
        djnz  r5, busy
finish: call  xff               ; one more byte after the last reply (KT7.15)
        serwt                   ; the frame's tail: >= T after the last fall
        set   CS
        cmpi  r4, 0
        beq   next
        mov   r0, r7
        andi  r0, 1
        bne   next              ; still idle: stay at T_INIT
        ldi   r4, 0             ; out of idle: data phase from the next one
        ldw   r0, T_DATA
        sett  r0                ; CS high, frame done (KT7.13)
        jmp   next

; ---- byte exchange: r0 out, r0 in (rxen: one SERRX per byte sent)
xff:    ldi   r0, 0xFF
xfer:   sertx r0
        serrx r0
        ret

; ---- r0 (0..255) out and into the CRC in r1 with polynomial r2; r0 in.
; CRC7 runs in bits 15:9 with POLY7, CRC16 in bits 15:0 with POLY16: the
; same MSB-first shift. Computed while the byte shifts.
txcrc:  sertx r0
        swap  r0                ; byte << 8
        xor   r1, r0
        ldi   r3, 8
crcbit: shl   r1
        bcc   crcnx
        xor   r1, r2
crcnx:  djnz  r3, crcbit
        serrx r0
        ret
