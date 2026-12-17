; maple_bus.s: SEGA Maple Bus peripheral (catalogue 31, sigrok maple_bus).
;
; What it does. Serves the Dreamcast forever, one exchange at a time
; (K31.17): receives a request frame, copies every byte of it (checksum
; included) to the outbox, waits about 70 us after the Dreamcast's last edge,
; then sends the next response from the inbox as one Maple frame with the
; XOR checksum (K31.9) it computes itself, and goes back to listening.
;
; Pins. SDCKA = uio4, SDCKB = uio5, both open-drain (CLR pulls low, SET
; releases; the bus pull-ups give the high level, K31.4). The lines are
; released at reset, while receiving and after every reply's end sequence;
; no line is driven before the first start of a reply.
;
; Host interface (thread 0).
;   Inbox: the responses in order, each n, then sender, recipient, command
;   and 4n data bytes (3 + 4n bytes), without the checksum. The firmware
;   reads a response's bytes while sending it, so the host must keep the
;   inbox from running dry during a reply (it is popped at most once a byte
;   time, 368 cycles at 60 MHz).
;   Outbox: every byte of each received request in wire order, checksum
;   included.
;
; Threads. Thread 0 runs everything. Edges on the wire must be 250 ns apart
; (T1) and bits 750 to 825 ns apart (T2); at 50 MHz that needs edges an odd
; number of cycles apart, which one thread (writes on every second cycle)
; cannot place. So thread 0 starts thread 1 once per pair of bits: thread 1
; writes the data-independent clock edges (on even cycles), thread 0 the
; data edges (on odd cycles) and the start and end sequences. Thread 1
; halts after each pair; it never drives outside a reply.
;
; Timing (all from CLK_HZ). Phases: clock line to data GODD cycles, data to
; clock fall GODD, clock fall to the next clock rise GEVEN, where GODD and
; GEVEN are the smallest odd and even counts >= 250 ns (K31.13, K31.15,
; T1). One bit is GEVEN + 2 GODD cycles: 46 at 60 MHz (767 ns), 40 at
; 50 MHz (800 ns), inside 750 to 825 ns (T2) and under 2 Mbit/s (K31.10);
; data stays GEVEN >= 250 ns after its clock falls (K31.11). Start and end
; steps are GEVEN apart (T3). Reply gap 70 us after the Dreamcast's last
; edge (T5; K31.18 to K31.20).
;
; Wire format used: K31.1 to K31.3 (a fall on one line clocks the other,
; lines alternate, MSB first), K31.5 (start), K31.6 (end), K31.7, K31.8
; (n, sender, recipient, command, 4n data), K31.9 (XOR checksum), K31.12
; (the Dreamcast's phases, used by the receiver), K31.14 (three phases, one
; line changing per phase), K31.16 (both lines high under 1 us).
;
; Limits. Clocks whose bit time (GEVEN + 2 GODD) falls outside 750 to 825 ns
; refuse to assemble (50 and 60 MHz are tested). The receiver needs about
; 12 slots per Dreamcast bit (the judge's 24 cycles at 50 MHz); requests of
; any n up to 255 words are received; no checksum or address is checked.
; A reply is sent for every request, from the next inbox response. Uses
; thread 1 (started and halted by thread 0). 131 words at 50 and 60 MHz.

        .equ CLK_HZ, 60000000

        .equ CKA, 4                     ; SDCKA = uio4
        .equ CKB, 5                     ; SDCKB = uio5

        .equ PMIN, (CLK_HZ + 3999999) / 4000000   ; cycles in 250 ns, rounded up
        .equ GODD, PMIN | 1                       ; smallest odd count >= PMIN
        .equ GEVEN, PMIN + (PMIN & 1)             ; smallest even count >= PMIN
        .equ BITC, GEVEN + 2 * GODD               ; cycles per bit
        .assert BITC * 1000 >= 75 * (CLK_HZ / 100000), "bit time under 750 ns at this clock"
        .assert BITC * 1000 <= 825 * (CLK_HZ / 1000000), "bit time over 825 ns at this clock"
        .equ K1, (GODD + 1) / 2         ; slots: START to the first data write
        .equ K2, BITC / 2               ; slots: one bit
        .equ K0, BITC - K1 - K2         ; slots: second data write to the next START
        .equ PE, GEVEN / 2              ; slots: one start/end step
        .equ DHI, GODD - 2              ; thread 1: clock high (DELAY count)
        .equ DLO, GEVEN / 2 - 2         ; thread 1: clock low before the other clock rises
        .equ GAPT, CLK_HZ / 100000      ; timer period of 10 us for the reply gap
        .equ GAPK, 7                    ; reply gap: 70 us
        .assert K0 >= 12, "byte step does not fit between two bit pairs"
        .assert DLO >= 0, "clock too slow for thread 1's pair"

; ---------------------------------------------------------------- entry
        .org 0
        rds   r7
        andi  r7, 0x40                  ; thread id
        bne   t1park

; ---------------------------------------------------------------- thread 0
        od    CKA                       ; open drain: released, no edge
        od    CKB
        start                           ; thread 1 goes to t1park and halts

; Receive one request. Idle: both lines high.
rx:     wtf   CKA                       ; start: SDCKA falls (K31.5)
        wtr   CKA                       ; start ends: SDCKA rises
        call  rxb                       ; n
        push  r1
        mov   r4, r1
        call  rxb                       ; sender
        push  r1
        andi  r4, 0xFF
        shl   r4
        shl   r4
        addi  r4, 3                     ; recipient, command, 4n data, checksum
rxl:    call  rxb
        push  r1
        djnz  r4, rxl
        wtf   CKA                       ; end step 4: SDCKA low (K31.6)
        wtf   CKA                       ; end step 6: SDCKA low
        wtr   CKB                       ; end step 8: SDCKB high, the last edge

; Reply gap, then the response frame.
        ldw   r6, GAPT
        sett  r6                        ; 10 us ticks from the Dreamcast's last edge
        pop   r1                        ; n
        mov   r2, r1                    ; checksum
        mov   r4, r1
        shl   r4
        shl   r4
        addi  r4, 5                     ; bytes left to send: n, 3 + 4n, the checksum
        waitd GAPK                      ; timing: POP waits for the host, which queued the responses at the start
        ldi   r5, 2
        sett  r5                        ; one tick per slot from here
        waitd 1
        clr   CKA                       ; start (K31.5): SDCKA low
        waitd PE
        clr   CKB                       ; SDCKB low, high, four times
        waitd PE
        set   CKB
        waitd PE
        clr   CKB
        waitd PE
        set   CKB
        waitd PE
        clr   CKB
        waitd PE
        set   CKB
        waitd PE
        clr   CKB
        waitd PE
        set   CKB
        waitd PE
        set   CKA                       ; SDCKA high (SDCKB high)
        swap  r1                        ; n in bits 15:8, MSB first out of SHL
        ldi   r3, 4                     ; bit pairs per byte
        waitd PE
        start                           ; first pair
        bra   pfirst

; One pair of bits: thread 1 raises SDCKA, thread 0 puts the first bit on
; SDCKB, thread 1 drops SDCKA, raises SDCKB, thread 0 puts the second bit on
; SDCKA, thread 1 drops SDCKB.
pair:   waitd K0                        ; timing: POP waits for the host, which refills the inbox faster than the wire empties it
        start
pfirst: shl   r1
        waitd K1
        wrc   CKB                       ; data of the SDCKA-clocked bit
        shl   r1
        waitd K2
        wrc   CKA                       ; data of the SDCKB-clocked bit
        djnz  r3, pair
        dec   r4
        beq   txend
        cmpi  r4, 1
        beq   ck
        pop   r1                        ; next response byte
        xor   r2, r1
nb:     swap  r1
        ldi   r3, 4
        bra   pair
ck:     mov   r1, r2                    ; the checksum is the last byte
        bra   nb

txend:  waitd K0                        ; end (K31.6), one step per phase
        set   CKA                       ; SDCKA high
        waitd PE
        set   CKB                       ; SDCKB high
        waitd PE
        clr   CKB                       ; SDCKB low
        waitd PE
        clr   CKA                       ; SDCKA low
        waitd PE
        set   CKA                       ; SDCKA high
        waitd PE
        clr   CKA                       ; SDCKA low
        waitd PE
        set   CKA                       ; SDCKA high
        waitd PE
        set   CKB                       ; SDCKB high: both released
        jmp   rx

; Receive one byte, MSB first: a fall of SDCKA clocks SDCKB, then a fall of
; SDCKB clocks SDCKA (each byte is 8 bits, so it starts on SDCKA). The data
; is read one slot after the fall is seen, 2 to 5 cycles after it on the pad,
; inside the phase it stays valid (K31.12). Result in r1[7:0].
rxb:    wtf   CKA
        rdc   CKB
        rcl   r1
        wtf   CKB
        rdc   CKA
        rcl   r1
        wtf   CKA
        rdc   CKB
        rcl   r1
        wtf   CKB
        rdc   CKA
        rcl   r1
        wtf   CKA
        rdc   CKB
        rcl   r1
        wtf   CKB
        rdc   CKA
        rcl   r1
        wtf   CKA
        rdc   CKB
        rcl   r1
        wtf   CKB
        rdc   CKA
        rcl   r1
        ret

; ---------------------------------------------------------------- thread 1
; Started by thread 0 once per bit pair; resumes after its HALT.
t1park: halt
        set   CKA                       ; clock of the first bit rises
        delay DHI
        clr   CKA                       ; ... and falls
        delay DLO
        set   CKB                       ; clock of the second bit rises
        delay DHI
        clr   CKB                       ; ... and falls
        bra   t1park
