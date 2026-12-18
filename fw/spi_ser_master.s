; SPI master on the serializer's mode 3 (SEMANTICS 15.8, D-087): mode 0
; (CPOL = 0, CPHA = 0), MSB first, full duplex, one thread.
; Host protocol on the inbox: [N] [N bytes]  -> CS_n low, N transfers, CS_n high.
; Every received byte is pushed to the outbox.
;
; The engine makes SCK and MOSI and samples MISO; the firmware drives CS_n
; and keeps one byte queued ahead of the shifter, so the bytes of a frame
; follow each other with no gap. SER_T is the symbol period T: an SCK half
; period is T cycles, so SCK = clk / (2 T), 15 MHz at T = 2 and 60 MHz.
; In the loop, SERTX of byte i + 1 waits for the shifter to take byte i
; (tx_hold free); SERRX then waits for the byte received with byte i - 1,
; complete 2 cycles after that; four slots later the next SERTX is issued,
; about 13 cycles after the shifter took byte i, inside the 16 T cycles of
; byte i for T >= 1. T = 1 needs a slave whose clock-to-out plus the pad
; round trip is under one cycle (15.8); T >= 2 leaves it three.
;
; Pins: SCK uio0 and MOSI uio1 (pair k = 0), MISO ui3 (firmware pin 11 + k),
; CS_n uo5. The 512-word tile only: a 256-word tile (SEMANTICS 19) has no
; mode 3, and keyer-s0 neither (spec-questions Q43).

.equ SER_T, 2
.assert SER_T >= 1, "spi_ser_master.s: SER_T must be at least 1"
.equ SPI_K, 0
.equ CFG, 3 | 16 | 32 | (SPI_K << 6)    ; mode 3, rxen, MSB first, cpol 0, cpha 0, pair SPI_K
.equ SCK,  uio0
.equ MOSI, uio1
.equ CSN,  uo5

spi_init:
        ldi   r1, SER_T
        sett  r1                ; the owner's timer gives the symbol ticks
        set   CSN
        clr   SCK               ; SCK at CPOL before the first frame (15.8)
        oen   SCK
        clr   MOSI
        oen   MOSI
        ldi   r0, CFG
        sercfg r0               ; this thread owns the engine
spi_frame:
        pop   r3                ; N
        cmpi  r3, 0
        beq   spi_frame
        clr   CSN
        pop   r0
        sertx r0                ; the first byte; the next tick starts the frame
        dec   r3                ; r3: bytes still to send
        beq   spi_last
spi_next:
        pop   r0
        sertx r0                ; queued behind the byte shifting out: no gap
        serrx r2                ; the byte received with the one before it
        push  r2
        dec   r3
        bne   spi_next
spi_last:
        serrx r2                ; the byte received with the last one
        push  r2
        serwt                   ; after the last trailing edge and rule 4's tick
        set   CSN
        bra   spi_frame
