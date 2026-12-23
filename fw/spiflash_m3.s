; spiflash_m3.s: Keyer programs and reads back an SPI NOR flash (Macronix
; MX25L1605D, 25-series) through serializer mode 3, the SPI master (T2-50).
;
; What it does. Thread 0 only. For each host message it runs, in this
; order and with no other frame:
;   1. WREN (06h) alone in a frame;
;   2. PP (02h, A23-16, A15-8, A7-0, the n data bytes);
;   3. RDSR (05h + one status byte) in one frame per poll, repeated until
;      a status byte with WIP (bit 0) = 0 is read;
;   4. READ (03h, the same three address bytes, then exactly n bytes
;      clocked), each byte read pushed to thread 0's outbox in order;
; then the next message. Every byte on the bus goes through serializer
; mode 3 (SPI mode 0: cpol 0, cpha 0, MSB first, pin set k = 2); CS_n is
; written by firmware, only while the engine is idle (after SERWT).
;
; Pins. SCK = uio4 (pin 4), MOSI = uio5 (pin 5), both push-pull and driven
; by the engine from the first frame on; MISO = ui5 (pin 13), from the
; flash; CS_n = uo5 (pin 21), firmware. At reset SCK is driven low first
; (OEN uio4; uio_out is 0 after reset), then CS_n goes high: 2 slots,
; 4 cycles, well inside T0's 1 us. SCK never moves by a pin instruction
; after that.
;
; Host interface. Thread 0's inbox, per message: n (1 to 8), A23-16,
; A15-8, A7-0, then the n data bytes (the host keeps them inside one
; 256-byte page). Thread 0's outbox: the n bytes read back, per message.
; Data bytes are popped while the PP frame runs: if the host is slower than
; the bus the frame pauses between bytes with SCK low and CS_n low (whole
; bytes only); the judge's feed (a byte per 64 cycles) gives pauses of
; about 1 us, far below T4's 100 us. Thread 1 is not used.
;
; Rate. SCK = CLK_HZ / (2 T_SCK). T_SCK = max(HALF, T_MISO) with
; HALF = ceil(CLK_HZ / (2 SCK_HZ)) and T_MISO the least T at which the
; engine's MISO sample (pad cycle of the rise + T, SPI_MODE3.md 3) comes
; at or after the flash's new bit (pad cycle of the fall + ceil(18 ns)):
; 2 T >= ceil(18 ns * CLK_HZ) + 1. Defaults: SCK_HZ = 15 MHz, T_SCK = 2 at
; 60 MHz (15 MHz SCK) and 2 at 50 MHz (12.5 MHz SCK); -D SCK_HZ=250000
; gives T_SCK = 120 at 60 MHz, 100 at 50 MHz. CS_n high between frames:
; SETD 0 + WAITD 2 after each rise, at least T_SCK + 3 cycles.
;
; Limits. n outside 1..8 is not checked (n = 0 would clock 65536 data
; bytes). A message that crosses a 256-byte page is the host's error. The
; outbox is written with a blocking PUSH: a host that never drains it
; stalls the READ frame between bytes (SCK low, CS_n low). No timeout on
; WIP: a flash that never finishes is polled forever. SCK_HZ must give
; SCK >= 10 kHz and <= 33 MHz (asserted).
;
; Facts relied on (TASK.md ids): KT50.1/2/16 (mode 0, MSB first, MOSI
; sampled at the rise, MISO changes after the fall), KT50.3/4 (SCK low at
; the CS_n edges, whole bytes), KT50.5/6 (WREN 06h alone before every PP;
; PP 02h + 3 address bytes + data), KT50.8/11 (busy after PP, only RDSR
; accepted), KT50.9/10 (RDSR 05h, status bit 0 WIP; READ 03h + 3 address
; bytes), KT50.12/13/22 (fR 33 MHz, fC 66 MHz, 10 kHz minimum, tCH/tCL),
; KT50.14 (CS_n high >= 40 ns), KT50.15/21 (MISO valid 18 ns after the fall
; on Keyer's pad: 2 cycles at 60 MHz, 1 at 50 MHz).

        .equ  CLK_HZ, 60000000
        .equ  SCK_HZ, 15000000

        .equ  HALF, (CLK_HZ + 2 * SCK_HZ - 1) / (2 * SCK_HZ)
        .equ  MISO_D, (18 * CLK_HZ + 999999999) / 1000000000   ; ceil(18 ns) in cycles
        .equ  T_MISO, (MISO_D + 2) / 2                         ; least T with 2 T >= MISO_D + 1
        .equ  T_SCK, HALF + (T_MISO - HALF) * (T_MISO > HALF)  ; max(HALF, T_MISO)

        .assert T_SCK >= HALF, "T below HALF"
        .assert 2 * T_SCK >= MISO_D + 1, "MISO would be sampled before the flash drives it"
        .assert CLK_HZ <= 33000000 * 2 * T_SCK, "SCK above fR (33 MHz)"
        .assert CLK_HZ >= 10000 * 2 * T_SCK, "SCK below 10 kHz"
        .assert T_SCK <= 65535, "timer period too large"

        .equ  CS, uo5                   ; CS_n, firmware
        .equ  SCK, uio4                 ; engine (pin set k = 2)
        .equ  MOSI, uio5                ; engine (pin set k = 2)

        ; SERCFG: k = 2 (7:6), msb (5), rxen (4), cpha 0 (3), cpol 0 (2), mode 3
        .equ  CFG_TX, (2 << 6) | (1 << 5) | 3              ; 0xA3, receive off
        .equ  CFG_RX, (2 << 6) | (1 << 5) | (1 << 4) | 3   ; 0xB3, receive on

        .equ  WREN, 0x06
        .equ  PP, 0x02
        .equ  RDSR, 0x05
        .equ  READ, 0x03

; ---------------------------------------------------------------- reset
start:  oen   SCK                       ; SCK: pull-up high -> driven low (CS_n still low, no rise)
        set   CS                        ; CS_n high: t0
        oen   MOSI                      ; MOSI driven (low) before the first frame
        ldw   r0, T_SCK
        sett  r0                        ; owner's timer: SCK half period
        ldi   r6, CFG_TX
        ldi   r7, CFG_RX
        sercfg r6                       ; mode 3, k = 2, SPI mode 0, MSB first, rx off

; ---------------------------------------------------------------- one message
msg:    pop   r1                        ; n
        pop   r2                        ; A23-16
        pop   r3                        ; A15-8
        pop   r4                        ; A7-0

        ; 1. WREN alone
        clr   CS
        seri  WREN
        serwt
        call  csup

        ; 2. PP, address, n data bytes (popped as they come)
        clr   CS
        seri  PP
        sertx r2
        sertx r3
        sertx r4
        mov   r5, r1
pp:     pop   r0
        sertx r0
        djnz  r5, pp                    ; bound 8
        serwt
        call  csup

        ; 3. RDSR, one frame per poll, until WIP = 0
        sercfg r7                       ; receive on (engine idle, SCK low)
poll:   clr   CS
        seri  RDSR
        seri  0                         ; status byte clock (MOSI free)
        serrx r0                        ; byte received during 05h: dropped
        serrx r0                        ; status
        serwt
        call  csup
        andi  r0, 1                     ; WIP
        bne   poll                      ; bound 255

        ; 4. READ, same address, exactly n data bytes clocked
        clr   CS
        seri  READ
        sertx r2                        ; held while 03h shifts
        serrx r0                        ; during 03h
        sertx r3
        serrx r0                        ; during A23-16
        sertx r4
        serrx r0                        ; during A15-8
        seri  0                         ; first data clock, held while A7-0 shifts
        serrx r0                        ; during A7-0
        mov   r5, r1
        dec   r5
        beq   rlast                     ; n = 1
rloop:  seri  0                         ; next data clock, held while the current one shifts
        serrx r0                        ; data byte
        push  r0
        djnz  r5, rloop                 ; bound 7
rlast:  serrx r0                        ; last data byte
        push  r0
        serwt
        call  csup
        sercfg r6                       ; receive off for the write frames
        jmp   msg

; ---------------------------------------------------------------- CS_n high, then the inter-frame gap
; CS_n rises after SERWT (SCK low); the gap is 2 ticks of T_SCK from a tick
; of unknown phase: at least T_SCK + 1 cycles before RET, so the next CS_n
; fall is at least T_SCK + 3 cycles after this rise (T5: max(HALF, 40 ns)).
csup:   set   CS
        setd  0
        waitd 2
        ret
