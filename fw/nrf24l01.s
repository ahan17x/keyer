; nrf24l01.s: Keyer drives a Nordic nRF24L01+ radio over SPI (TASK T2-4).
;
; What it does. Thread 0 is the radio's microcontroller: SPI master (mode 0,
; MSB first, 250 kHz: every SCK phase one timer tick of CLK_HZ / 500000
; cycles = 2 us) plus CE, reading MISO and IRQ. It takes requests from its
; inbox, back to back, and does each completely and in order:
;   0x02 reg n v1..vn  one transaction 0x20|reg, v1..vn.           Outbox: nothing.
;   0x03 reg n         one transaction reg, then n bytes of 0xFF.  Outbox: the n
;                      MISO bytes after STATUS, in the order received.
;   0x01 n p1..pn      transmit: transaction 0xA0, p1..pn; CE high 12 us
;                      (6 ticks), then low; wait for IRQ low; transaction 0xFF
;                      (its MISO byte is STATUS s); transaction 0x27, s & 0x70;
;                      if s bit 4 (MAX_RT), transaction 0xE1. Outbox: s.
;   Any other first byte is dropped.
;
; Pins. CSN uio4 (push-pull output, SET before OEN: no glitch), SCK uo5,
; MOSI uo6, CE uo7; MISO ui3, IRQ ui4 (active low). Thread 1 is not used.
;
; Timing. Every SCK phase is exactly one tick (2 us; 120 cycles at 60 MHz,
; 100 at 50 MHz). Each byte restarts the timer (SETT), so the gap before a
; byte's first SCK rise (after CSN falls, or after the previous byte's last
; fall) is at least one tick. MOSI changes one to three slots after SCK falls
; (or while CSN is high), so it is set up almost a whole phase before the
; rise. The last SCK fall is followed by a whole tick before CSN rises, and
; CSN stays high at least one tick. CE rises with CSN high after the
; W_TX_PAYLOAD transaction, stays high 6 ticks (12 us) and falls before the
; IRQ wait; the next CSN fall comes after IRQ (250 us or more after CE rose).
; MISO is sampled in the slot after SCK rises (the synchroniser shows the
; level from two cycles earlier, which the radio set 55 ns after the fall).
;
; Limits. n is not checked (1..5 for registers, 1..32 for payloads; n = 0
; would mean 256). The IRQ wait has no timeout: a transmit whose IRQ never
; falls (radio not a powered-up transmitter) blocks the thread for good.
; Inbox bytes are popped as needed, also between bytes of a transaction (a
; longer gap between bytes is allowed); PUSH blocks while the outbox is full.
; CLK_HZ from 5 MHz (the bit loop needs a tick of 10 cycles or more) up to
; 32.7675 GHz (period fits 16 bits).
;
; Facts relied on (TASK.md): KT4.1 (SPI <= 10 Mbit/s; we use 250 kHz),
; KT4.2 (one command per CSN-low), KT4.3 (STATUS during the command byte),
; KT4.4 (MSB first, data bytes as given), KT4.5 (W_REGISTER 0x20|reg,
; R_REGISTER reg, W_TX_PAYLOAD 0xA0, NOP 0xFF, FLUSH_TX 0xE1), KT4.6 (SPI
; timing), KT4.7 (mode 0), KT4.8 (CE >= 10 us, CE rise >= 4 us before CSN
; falls), KT4.9 (a CE pulse of 10 us sends one packet), KT4.10 (IRQ falls on
; TX_DS or MAX_RT, rises when 1 is written to the bit), KT4.11 (payload stays
; after MAX_RT: FLUSH_TX), KT4.12 (STATUS bit 5 TX_DS, bit 4 MAX_RT),
; KT4.16 (registers written with CE low).

.equ CLK_HZ, 60000000
.equ HALF, CLK_HZ / 500000                  ; cycles per SCK phase (2 us)
.equ CE_TICKS, (12 * (CLK_HZ / 1000) + HALF * 1000 - 1) / (HALF * 1000)   ; 12 us of CE in ticks
.assert HALF >= 10, "the bit loop needs at least 10 cycles per SCK phase"
.assert HALF <= 65535, "the timer period must fit 16 bits"
.assert CE_TICKS * HALF * 100000 >= 10 * CLK_HZ / 10, "CE must stay high at least 10 us"
.assert CE_TICKS <= 255, "WAITD takes at most 255 ticks"

.equ CSN,  uio4
.equ SCK,  uo5
.equ MOSI, uo6
.equ CE,   uo7
.equ MISO, ui3
.equ IRQ,  ui4

; r0 byte out (xfer), r1 byte in (xfer, low 8 bits), r2 bit count,
; r3 byte count, r4 command / STATUS, r6 timer period.

start:
        set     CSN                 ; output register 1 first: no CSN glitch
        oen     CSN
        ldw     r6, HALF
main:
        pop     r4
        cmpi    r4, 0x01
        beq     tx
        cmpi    r4, 0x02
        beq     wreg
        cmpi    r4, 0x03
        beq     rreg
        bra     main

; 0x02 reg n v1..vn: W_REGISTER
wreg:
        pop     r0
        ori     r0, 0x20
        pop     r3
        clr     CSN
        call    xfer
wloop:
        pop     r0
        call    xfer
        djnz    r3, wloop
        call    endtx
        bra     main

; 0x03 reg n: R_REGISTER, n bytes back
rreg:
        pop     r0
        pop     r3
        clr     CSN
        call    xfer
rloop:
        ldi     r0, 0xFF
        call    xfer
        push    r1
        djnz    r3, rloop
        call    endtx
        bra     main

; 0x01 n p1..pn: transmit
tx:
        pop     r3
        ldi     r0, 0xA0
        clr     CSN
        call    xfer
tloop:
        pop     r0
        call    xfer
        djnz    r3, tloop
        call    endtx               ; CSN high, a tick has passed
        set     CE
        sett    r6
        waitd   CE_TICKS            ; CE high 12 us
        clr     CE
        wt0     IRQ                 ; TX_DS or MAX_RT
        clr     CSN                 ; NOP: read STATUS
        ldi     r0, 0xFF
        call    xfer
        call    endtx
        mov     r4, r1
        andi    r4, 0xFF            ; s
        clr     CSN                 ; W_REGISTER STATUS, s & 0x70
        ldi     r0, 0x27
        call    xfer
        mov     r0, r4
        andi    r0, 0x70
        call    xfer
        call    endtx
        mov     r0, r4
        andi    r0, 0x10            ; MAX_RT?
        beq     txdone
        clr     CSN                 ; FLUSH_TX
        ldi     r0, 0xE1
        call    xfer
        call    endtx
txdone:
        push    r4
        bra     main

; xfer: one SPI byte with CSN low and SCK low. Sends r0[7:0] MSB first,
; shifts the MISO bits into r1 (its low byte is the received byte).
; Restarts the timer: a whole tick before the first rise, each phase one
; tick, a whole tick after the last fall. Clobbers r0, r2, C, Z.
xfer:
        sett    r6
        swap    r0                  ; byte to bits 15:8
        ldi     r2, 8
xbit:
        shl     r0                  ; C = next bit
        wrc     MOSI                ; SCK is low
        waitd   1                   ; SCK low phase
        set     SCK
        rdc     MISO                ; level from before the rise
        rcl     r1
        waitd   1                   ; SCK high phase
        clr     SCK
        djnz    r2, xbit
        waitd   1                   ; last SCK fall to CSN rise or next byte
        ret

; endtx: CSN high for at least a tick.
endtx:
        set     CSN
        sett    r6
        waitd   1
        ret
