.equ CLK_HZ, 60000000
; am230x.s: Keyer as an Aosong AM2302/AM2320 (DHT22) humidity and temperature
; sensor on the Aosong single-wire bus (task 45).
;
; What it does. Per reading, thread 0 pops MODE, RH_hi, RH_lo, T_hi, T_lo,
; computes the checksum (low 8 bits of the sum of the four bytes, K45.7)
; and then:
;   MODE 0: waits for the host's start signal (line low, then the rise; the
;           low is not timed, K45.2) and answers;
;   MODE 1: keeps the line released 1.2 ms (from cycle 0, or from the
;           previous end release), pulls it low 1.0 ms (its own start
;           signal, inside K45.2), releases it and answers.
; The answer (K45.3, K45.4, K45.5, K45.9): Tgo 30 us after the release, a
; response low of 80 us and high of 80 us, 40 bits (each a 50 us low, then
; released 27 us for 0 or 70 us for 1; RH_hi, RH_lo, T_hi, T_lo, checksum,
; MSB first, K45.6), then a 50 us end low and the release. After the end
; release it pushes the checksum to the outbox, then takes the next reading.
; One start, one answer (K45.10): in MODE 0 it never answers without the
; host's low and rise.
;
; Pins. uio4 only, open drain (OD mode set first, so reset makes no edge;
; Keyer pulls low or releases, never drives high, K45.1). It pulls low only
; for its response, bits, end low and, in MODE 1, its own start low; in
; MODE 0 it waits for the line low, then high (the host's release), so it
; never pulls while the host holds the line low. Its own end release is
; seen high by the synchroniser long before that WT0 (the PUSH and POPs
; come between), and a host low that began before the reading's bytes
; arrived is still answered, at its release.
;
; Host interface. Thread 0 inbox: 5 bytes per reading, MODE (0 or 1),
; RH_hi, RH_lo, T_hi, T_lo. Thread 0 outbox: one byte per reading, the
; checksum sent, pushed after that reading's end release. Loops for ever.
; Thread 1 is not used.
;
; Timing. One timer tick = TICK = CLK_HZ / 1 MHz cycles = 1 us (60 cycles at
; 60 MHz, 50 at 50 MHz, 2 at 2 MHz). Every line edge is written exactly one
; slot after the WAITD that times it (two slots after it for every edge),
; so every interval between edges the firmware makes is an exact number of
; microseconds at every clock. Tgo in MODE 0 starts at the host's rise,
; seen through the pin synchroniser: TGO0 ticks are shortened by the
; measured overhead (about 11 cycles) so Tgo stays near 30 us at 2 MHz too.
;
; Limits. CLK_HZ must be a whole number of MHz, at least 2 MHz, and at most
; 65.535 MHz (TICK fits the 16-bit period). The MODE 1 idle counts from the
; first SETT (a few cycles after cycle 0, plus the time to receive the first
; reading's 5 bytes if they are not yet in the inbox). The outbox push
; blocks if the host leaves 16 checksums unread.
;
; TASK.md facts relied on: K45.1 (open drain, pull-up), K45.2 (start low
; 0.8 to 20 ms), K45.3 (Tgo 20 to 40 us), K45.4 (response 75 to 85 us low
; and high), K45.5 (bit low 48 to 55 us, high 22 to 30 / 68 to 75 us),
; K45.6 (byte order, MSB first), K45.7 (checksum), K45.8 (encoding, bytes
; sent as given), K45.9 (end low 45 to 55 us), K45.10 (one start, one
; answer), K45.11 (2 s between readings on a real sensor; not needed here),
; K45.12 (decoder windows, all met by the narrower targets).

.equ LINE,   4                          ; uio4
.equ TICK,   CLK_HZ / 1000000           ; cycles per microsecond
.assert TICK * 1000000 == CLK_HZ, "CLK_HZ must be a whole number of MHz"
.assert TICK >= 2, "CLK_HZ must be at least 2 MHz"
.assert TICK <= 65535, "TICK must fit the 16-bit timer period"

.equ TGO1,   30                         ; us, from Keyer's own release (MODE 1)
.equ OVH0,   11                         ; cycles from the host's rise to the SETT tick grid, measured
.equ TGO0,   30 - (OVH0 + TICK / 2) / TICK   ; ticks, MODE 0
.equ TREL,   80
.equ TREH,   80
.equ TLOW,   50
.equ TH0,    27
.equ TH1,    70
.equ TEN,    50
.equ IDLE_T, 240                        ; MODE 1 idle: 5 x 240 us = 1.2 ms
.equ STLO_T, 200                        ; MODE 1 start low: 5 x 200 us = 1.0 ms

start:
        od    LINE                      ; open drain, released (no edge)
        ldw   r7, TICK
        sett  r7                        ; 1 us ticks from here (MODE 1 idle counts from here)

reading:
        pop   r0                        ; MODE
        pop   r1                        ; RH_hi
        pop   r4                        ; RH_lo
        mov   r5, r1
        add   r5, r4
        swap  r1
        or    r1, r4                    ; r1 = RH
        pop   r2                        ; T_hi
        pop   r4                        ; T_lo
        add   r5, r2
        add   r5, r4
        swap  r2
        or    r2, r4                    ; r2 = T
        andi  r5, 255                   ; r5 = checksum (K45.7)
        mov   r3, r5
        swap  r3                        ; r3 = checksum << 8: r1:r2:r3 is the 40-bit frame
        ldi   r6, 40                    ; bits to send
        cmpi  r0, 1
        beq   own

; MODE 0: the host's start signal
host:
        wt0   LINE                      ; the host pulls low (or already holds it low)
        wt1   LINE                      ; the host releases: Tgo counts from here
        sett  r7
        waitd TGO0
        bra   respond                   ; (the one-slot filler before the edge)

; MODE 1: Keyer's own start signal
own:
        waitd IDLE_T                    ; timing: the POPs (and the PUSH) wait for the host's bytes; the bytes are queued long before
        waitd IDLE_T
        waitd IDLE_T
        waitd IDLE_T
        waitd IDLE_T
        nop
        clr   LINE                      ; start low
        waitd STLO_T
        waitd STLO_T
        waitd STLO_T
        waitd STLO_T
        waitd STLO_T
        nop
        set   LINE                      ; release: Tgo counts from here
        waitd TGO1
        nop
respond:
        clr   LINE                      ; response low
        waitd TREL
        nop
        set   LINE                      ; response high
        waitd TREH
        nop
bit:
        clr   LINE                      ; bit low
        shl   r3
        rcl   r2
        rcl   r1                        ; C = next bit, MSB first
        waitd TLOW
        nop
        set   LINE                      ; bit high
        bcs   one
        waitd TH0
        djnz  r6, bit
        clr   LINE                      ; end low
        bra   endlow
one:
        waitd TH1
        djnz  r6, bit
        clr   LINE                      ; end low
endlow:
        waitd TEN
        nop
        set   LINE                      ; end release
        push  r5                        ; the checksum sent
        jmp   reading
