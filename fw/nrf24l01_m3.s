; nrf24l01_m3.s: Keyer as the controller of a Nordic nRF24L01+ radio, every
; SPI byte through the serializer's SPI master (mode 3, SPI_MODE3.md).
;
; What it does
;   Thread 0 reads requests from its inbox and turns each into the radio's
;   SPI commands (KT4.20), one command per CSN-low transaction (KT4.2),
;   requests strictly in order, each wholly on the wire before the next:
;     01 n p1..pn   transmit (n 1..32): W_TX_PAYLOAD 0xA0 p1..pn; CE pulse
;                   >= 10 us (KT4.8); wait for IRQ low (KT4.10); NOP 0xFF,
;                   which returns STATUS s; W_REGISTER STATUS 0x27, s & 0x70
;                   (KT4.12, KT4.11); FLUSH_TX 0xE1 if s bit 4 (MAX_RT) is
;                   set (KT4.11). Pushes s to the outbox.
;     02 a n d1..dn write register (n 1..5): W_REGISTER 0x20|a, d1..dn (KT4.5).
;     03 a n        read register (n 1..5): R_REGISTER a, then n bytes of
;                   0xFF; pushes the n bytes that follow STATUS on MISO, in
;                   wire order (KT4.3, KT4.4, KT4.5).
;   Any other first byte is dropped. Thread 1 is not used.
;
; Pins
;   SCK  uio4 (pin 4)  serializer, pin set k = 2, push-pull, idles low
;   MOSI uio5 (pin 5)  serializer, MSB first (KT4.4)
;   MISO ui5  (pin 13) serializer input
;   CSN  uo5  (pin 21) firmware, active low; raised at start
;   CE   uo7  (pin 23) firmware; low except for the transmit pulse
;   IRQ  ui4  (pin 12) firmware input, active low
;   Serializer configuration: mode 3, cpol 0, cpha 0 (SPI mode 0, KT4.7),
;   MSB first, k = 2; rxen 1 for the transactions that read MISO (NOP,
;   R_REGISTER), 0 for the write-only ones. SERCFG is executed only while
;   the serializer is idle and CSN is high.
;
; Host interface: thread 0 inbox (requests above), thread 0 outbox (STATUS
;   of a transmit, register bytes of a read).
;
; Timing (all from CLK_HZ and SCK_HZ)
;   T = max(ceil(CLK_HZ / (2 SCK_HZ)), ceil(65 ns x CLK_HZ), 2): SCK =
;   CLK_HZ / (2 T) <= SCK_HZ <= 10 MHz (KT4.1); every SCK phase is T cycles
;   >= 65 ns, which covers Tch, Tcl >= 40 ns (KT4.6) and the MISO rule
;   (Tcd 55 ns + 10 ns pad round trip, KT4.6, KT4m3.1).
;   60 MHz: T = 4, SCK 7.5 MHz. 50 MHz: T = 4, SCK 6.25 MHz.
;   -D SCK_HZ=250000: T = 120 at 60 MHz, 100 at 50 MHz, SCK 250 kHz.
;   CSN fall to the first SCK rise: at least T + 3 cycles (>= 65 ns >= the
;   48 ns of Tcsd/Tcc). SERWT before every CSN rise (Tcch). CSN stays high
;   at least 2 (1 + TCWH_D) cycles + 2 slots >= 50 ns (Tcwh). CE high for
;   at least CE_TICKS - 1 ticks > 10 us (KT4.8, Thce); CE rises and falls
;   while CSN is high, and the next CSN fall is >= 10 us after the rise
;   (KT4.9 Tpece2csn 4 us, KT4.16 CE low at every CSN fall).
;
; Limits
;   No timeout on IRQ: a transmit waits for IRQ low for ever (the radio
;   always raises TX_DS or MAX_RT, KT4.10). n is not range-checked (n = 0
;   would loop 65536 times); the host keeps to 1..32 and 1..5. The outbox
;   is pushed with blocking PUSH, inside the read transaction.
;   Clocks: any CLK_HZ for which CE_TICKS <= 255 (the .assert below).
;
; Facts relied on: KT4.1 KT4.2 KT4.3 KT4.4 KT4.5 KT4.6 KT4.7 KT4.8 KT4.9
;   KT4.10 KT4.11 KT4.12 KT4.13 KT4.16 KT4.20 KT4.21 KT4m3.1.

        .equ CLK_HZ, 60000000
        .equ SCK_HZ, 7500000            ; 60 MHz / (2 x 4): the fastest the MISO rule allows

        .equ T_SCK, (CLK_HZ + 2 * SCK_HZ - 1) / (2 * SCK_HZ)
        .equ T_MISO, (65 * CLK_HZ + 999999999) / 1000000000
        .equ T_A, T_SCK + (T_MISO - T_SCK) * (T_MISO > T_SCK)
        .equ T, T_A + (2 - T_A) * (2 > T_A)

        .equ CE_CYC, (CLK_HZ * 10 + 999999) / 1000000          ; 10 us in cycles
        .equ CE_TICKS, (CE_CYC + T - 1) / T + 2               ; SETD 0 + WAITD: >= CE_TICKS - 1 ticks
        .equ TCWH_D, (50 * CLK_HZ + 1999999999) / 2000000000  ; extra slots with CSN high

        .assert CLK_HZ / (2 * T) <= SCK_HZ, "SCK above SCK_HZ"
        .assert CLK_HZ / (2 * T) <= 10000000, "SCK above 10 MHz (KT4.1)"
        .assert T * 1000000000 >= 65 * CLK_HZ, "SCK phase under 65 ns"
        .assert T <= 65535, "T does not fit SETT"
        .assert CE_TICKS <= 255, "CE pulse does not fit one WAITD"
        .assert TCWH_D <= 255, "Tcwh delay too long"

        .equ SCK, uio4
        .equ MOSI, uio5
        .equ CSN, uo5
        .equ CE, uo7
        .equ IRQ, ui4

        .equ CFG_W, 0xA3                ; k 2, MSB first, rxen 0, cpha 0, cpol 0, mode 3
        .equ CFG_R, 0xB3                ; the same with rxen 1

; ---------------------------------------------------------------- reset
start:
        set   CSN                       ; CSN inactive before anything else
        clr   CE
        clr   SCK                       ; SCK at cpol 0
        clr   MOSI
        oen   SCK
        oen   MOSI
        ldw   r0, T
        sett  r0                        ; owner's timer: one SCK phase per tick
        ldi   r0, CFG_W
        sercfg r0                       ; thread 0 owns the serializer

; ---------------------------------------------------------------- request loop
main:
        pop   r0
        cmpi  r0, 1
        beq   transmit
        cmpi  r0, 2
        beq   wreg
        cmpi  r0, 3
        beq   rreg
        bra   main                      ; unknown request byte: dropped

; 02 a n d1..dn: W_REGISTER 0x20 | a, d1..dn
wreg:
        pop   r1                        ; a
        pop   r2                        ; n
        andi  r1, 0x1F
        ori   r1, 0x20
        ldi   r3, CFG_W
        sercfg r3
        clr   CSN
        sertx r1
wloop:
        pop   r4
        sertx r4
        djnz  r2, wloop                 ; bound 5
        call  csn_up
        bra   main

; 03 a n: R_REGISTER a, n bytes 0xFF; push the n bytes after STATUS
rreg:
        pop   r1                        ; a
        pop   r2                        ; n
        andi  r1, 0x1F
        ldi   r3, CFG_R
        sercfg r3
        clr   CSN
        sertx r1
        serrx r4                        ; STATUS: not reported
rloop:
        seri  0xFF
        serrx r4
        push  r4
        djnz  r2, rloop                 ; bound 5
        call  csn_up
        bra   main

; 01 n p1..pn: transmit
transmit:
        pop   r2                        ; n
        ldi   r3, CFG_W
        sercfg r3
        clr   CSN
        seri  0xA0                      ; W_TX_PAYLOAD
tloop:
        pop   r4
        sertx r4
        djnz  r2, tloop                 ; bound 32
        call  csn_up
        set   CE                        ; CSN is high
        setd  0
        waitd CE_TICKS                  ; >= CE_TICKS - 1 ticks > 10 us
        clr   CE                        ; before the next CSN fall
        wt0   IRQ                       ; TX_DS or MAX_RT
        ; NOP: STATUS s
        ldi   r3, CFG_R
        sercfg r3
        clr   CSN
        seri  0xFF
        serrx r5                        ; s
        call  csn_up
        ; W_REGISTER STATUS, s & 0x70
        ldi   r3, CFG_W
        sercfg r3
        clr   CSN
        seri  0x27
        mov   r4, r5
        andi  r4, 0x70
        sertx r4
        call  csn_up
        ; FLUSH_TX after MAX_RT
        mov   r4, r5
        andi  r4, 0x10
        beq   tdone
        clr   CSN
        seri  0xE1
        call  csn_up
tdone:
        push  r5
        bra   main

; end of a transaction: last clock done, CSN up, Tcwh
csn_up:
        serwt
        set   CSN
        delay TCWH_D
        ret
