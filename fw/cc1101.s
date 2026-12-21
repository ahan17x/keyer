; cc1101.s: Keyer as the SPI master (the microcontroller) of a TI CC1101 radio.
;
; What it does. Thread 0 takes transactions from its inbox and runs each one
; in its own CSn-low window: CSn low, wait for CHIP_RDYn (SO low), then the
; header byte H and its N data bytes on SI, MSB first, SPI mode 0, then CSn
; high. Every byte clocked in on SO (sampled while SCLK is high) is pushed to
; the outbox: the status byte for H first, then one byte per data byte, so
; 1 + N bytes per transaction. Only thread 0 runs.
;
; Pins. uo5 (pin 21) SCLK, uo6 (pin 22) SI (MOSI), uo7 (pin 23) CSn, all
; outputs; ui3 (pin 11) SO (MISO), input.
;
; Host interface. Inbox: H, N (0..255), then N bytes to send after H (for a
; strobe N = 0; for a read the host still gives N bytes, sent as given).
; Outbox: 1 + N bytes per transaction, in bus order. The firmware sends
; whatever header it is given; it never splits or merges transactions.
;
; Timing. The thread timer ticks once a microsecond (TICK = CLK_HZ / 1e6
; cycles) and is restarted (SETT) at every SCLK and CSn edge and after every
; wait on an outside event, so each interval below is a minimum counted from
; the edge (or from the end of the outside wait) and never comes short:
;   SCLK high >= 2 us, SCLK low >= 2 us (250 kHz, KT19.7 allows 10 MHz);
;   SI is written at the start of the low phase, >= 2 us before the rise;
;   CSn low, then SO seen low, then >= 2 us to the first rise (KT19.5);
;   the last fall to CSn high >= 2 us; CSn high >= 2 us, also after reset.
; At reset CSn (uo7) is 0, so CSn is raised before any SCLK edge.
;
; Limits. CLK_HZ must be a whole number of MHz with TICK <= 255 (checked by
; .assert). The wait for SO low has no timeout: if the radio never becomes
; ready the thread waits forever (by design; KT19.9 150 us, KT19.18 SRES).
; A full outbox (host not draining) or an empty inbox only stretches a
; phase while SCLK is low or CSn is high, never shortens one.
;
; TASK.md facts relied on: KT19.1 (4-wire SPI, CC1101 is the slave),
; KT19.2 (MSB first), KT19.3 and KT19.10 (header layout, strobes have no
; data; burst runs until CSn rises: one transaction per window), KT19.4
; (mode 0, SCLK idles low, SI sampled on the rise), KT19.5 and KT19.19
; (wait for SO low before the first rise), KT19.6 (status byte on SO during
; the header and write data), KT19.7 (SCLK and CSn timing minimums),
; KT19.9, KT19.16 and KT19.18 (SO held high after SPWD/SXOFF and SRES).

        .equ CLK_HZ, 60000000
        .equ TICK, CLK_HZ / 1000000      ; core cycles per microsecond
        .assert TICK * 1000000 == CLK_HZ, "CLK_HZ must be a whole number of MHz"
        .assert TICK <= 255, "TICK must fit LDI"
        .assert TICK >= 2, "TICK too small"
        .equ HALF, 2                     ; SCLK half period and CSn guards, in us

        .equ SCLK, 21                    ; uo5
        .equ SI, 22                      ; uo6
        .equ CSN, 23                     ; uo7
        .equ SO, 11                      ; ui3

; r0 byte being sent (in bits 15:8), r1 byte received, r2 bit count,
; r4 data bytes left, r7 TICK.

start:  ldi   r7, TICK
        clr   SCLK
        set   CSN                        ; first CSn rise, before any SCLK edge
        sett  r7
        waitd HALF                       ; CSn high >= 2 us before the first window

next:   pop   r0                         ; header H
        pop   r4                         ; N
        clr   CSN                        ; open the window (SCLK is low)
        wt0   SO                         ; chip ready: SO low (KT19.5)
        sett  r7                         ; 2 us from SO seen low (and from CSn fall)

byte:   swap  r0                         ; byte to bits 15:8
        ldi   r2, 8
bit:    shl   r0                         ; C = next bit, MSB first
        wrc   SI                         ; SI changes while SCLK is low
        waitd HALF                       ; low phase >= 2 us, SI set >= 2 us before the rise
        set   SCLK                       ; rising edge: the CC1101 samples SI
        sett  r7
        rdc   SO                         ; SO, stable since the last falling edge
        rcl   r1
        waitd HALF                       ; high phase >= 2 us
        clr   SCLK                       ; falling edge: the CC1101 shifts SO
        sett  r7
        djnz  r2, bit
        push  r1                         ; the byte read on SO
        cmpi  r4, 0
        beq   close
        addi  r4, -1
        pop   r0                         ; next data byte
        sett  r7                         ; low phase counted again after the waits
        bra   byte

close:  sett  r7                         ; counted again after the push
        waitd HALF                       ; last fall to CSn high >= 2 us
        set   CSN                        ; close the window (SCLK is low)
        sett  r7
        waitd HALF                       ; CSn high >= 2 us
        jmp   next
