; x2444m.s: Keyer as the master of a Xicor X2444 serial NOVRAM (T2-18).
;
; What it does. Thread 0 takes X2444 instructions from its inbox and sends
; each as one CE-framed frame: the instruction byte (1 A3 A2 A1 A0 I2 I1 I0,
; KT18.4) MSB first, then for WRITE (I = 011) the 16-bit word bit 15 first
; (KT18.16), and for READ (I = 11x) 16 more SK pulses during which it reads
; DO (KT18.11) and pushes the word to the outbox. Every other instruction
; (WRDS, STO, SLEEP, WREN, RCL) is an 8-pulse frame (KT18.5). The byte is
; sent as received; write enable and recall latches (KT18.7, KT18.8) are the
; host's business.
;
; Pins. CE = uo5 (pin 21, active high, KT18.2), SK = uo6 (pin 22),
; DI = uo7 (pin 23, sampled by the chip on SK rises, MSB first, KT18.3),
; DO = ui3 (pin 11, input; 0 outside a READ's data bits, KT18.6). Idle
; (and after reset): CE, SK and DI low.
;
; Host interface. Thread 0 inbox: the instruction byte (bit 7 is 1), and
; for a WRITE two more bytes, the word's high byte then low byte. Thread 0
; outbox: for each READ the word's high byte, then the low byte. One frame
; per instruction, in order. No power-up wait (KT18.15). Thread 1 unused.
;
; Line timing, in cycles of CLK_HZ, with T = 1 us rounded up to an even
; number of cycles (60 at 60 MHz, 50 at 50 MHz) and P = 2T = 2 us:
; - SK runs at 250 kHz: every high and low phase is exactly P (KT18.9,
;   at most 1 MHz, 400 ns a phase). Every SK edge, CE edge and the DO sample
;   is the instruction right after a WAITD on the T grid.
; - DI changes a few slots after an SK fall (or after the CE rise), so at
;   least P - 10 cycles before the next rise and P after the last rise
;   (tDS 400 ns, tDH 80 ns, KT18.10); it does not change during a READ's
;   16 data clocks.
; - First SK rise P + 2 cycles after CE rises (tCES); CE falls P after the
;   last SK fall (tCEH); CE stays low at least P between frames (tCDS,
;   KT18.10; recall 2 us, KT18.12) and at least 5 ms after a STO frame
;   (KT18.13).
; - DO is sampled T = 1 us after each SK fall of a READ's data clocks (the
;   chip drives it 375 ns after the fall, KT18.11), so the bit read before
;   rise 9 + k is bit 15 - k.
;
; Limits. CLK_HZ from 27 MHz (T >= 28 cycles keeps every WAITD on time; .assert
; refuses lower) to 655 MHz (the 100 us timer period of the 5 ms STO wait
; fits 16 bits). Tested at 60 and 50 MHz.
; A frame waits for its whole instruction (1 or 3 bytes) in the inbox before
; CE rises, so no wait stretches a frame. The outbox push blocks while the
; outbox is full (after CE fell; only delays the next frame).
;
; Facts relied on (TASK.md): KT18.2, KT18.3, KT18.4, KT18.5, KT18.6,
; KT18.9, KT18.10, KT18.11, KT18.12, KT18.13, KT18.15, KT18.16 (and KT18.17,
; KT18.18 for the frame and word counts the decoder sees; KT18.1, KT18.7,
; KT18.8, KT18.14, KT18.19 as background).

        .equ CLK_HZ, 60000000

        .equ CE, 21                     ; uo5
        .equ SK, 22                     ; uo6
        .equ DI, 23                     ; uo7
        .equ DO, 11                     ; ui3

        .equ T,  ((CLK_HZ + 1999999) / 2000000) * 2   ; 1 us, even, rounded up
        .equ P,  2 * T                                ; 2 us: SK phase
        .equ TSTO, (CLK_HZ + 9999) / 10000            ; 100 us: 50 of them are 5 ms
        .assert T * 1000000000 >= 1000 * CLK_HZ, "T shorter than 1 us"
        .assert P * 500000 >= CLK_HZ, "SK phase shorter than P"
        .assert (T - 2) * 1000000000 >= 375 * CLK_HZ, "DO sample less than 375 ns after the SK fall"
        .assert T >= 28, "CLK_HZ below 27 MHz: the READ loop misses its WAITD"
        .assert TSTO <= 65535, "CLK_HZ too high for the 5 ms timer"
        .assert TSTO * 50 * 1000 >= 5 * CLK_HZ, "STO wait shorter than 5 ms"

        .org 0
reset:  clr   CE
        clr   SK
        clr   DI

main:   pop   r0                        ; instruction byte
        mov   r5, r0                    ; kept for the frame's shape
        mov   r3, r0
        andi  r3, 7
        cmpi  r3, 3
        bne   nowr
        pop   r1                        ; WRITE: high byte
        pop   r3                        ;        low byte
        swap  r1
        or    r1, r3                    ; r1 = word
nowr:   ori   r0, 0x80                  ; the leading 1 (bit 7 is always 1)
        swap  r0                        ; instruction in r0[15:8]
        ldw   r4, T
        sett  r4                        ; T grid starts here
        set   CE
        ldi   r2, 8
        call  txbits                    ; 8 instruction pulses
        mov   r3, r5
        andi  r3, 7
        cmpi  r3, 3
        beq   dowr
        andi  r3, 6
        cmpi  r3, 6
        beq   dord
        clr   DI
        bra   fend

dowr:   mov   r0, r1
        ldi   r2, 16
        call  txbits                    ; 16 data pulses, bit 15 first
        clr   DI
        bra   fend

dord:   clr   DI                        ; after the 8th fall: SK low, DI ignored
        ldi   r2, 16
        ldi   r1, 0
rxbit:  waitd 1                         ; 1 us after the SK fall
        rdc   DO                        ; DO = bit 15 - k
        rcl   r1
        waitd 1
        set   SK
        waitd 2
        clr   SK
        djnz  r2, rxbit
        ; fall through: r1 = word

fend:   waitd 2                         ; tCEH: P after the last SK fall
        clr   CE
        mov   r3, r5
        andi  r3, 7
        cmpi  r3, 1
        beq   isto
        waitd 2                         ; tCDS: CE low P
        bra   post

isto:   ldw   r4, TSTO
        sett  r4
        waitd 50                        ; store: 5 ms with CE low

post:   mov   r3, r5
        andi  r3, 6
        cmpi  r3, 6
        bne   main
        mov   r3, r1
        swap  r3
        push  r3                        ; high byte
        push  r1                        ; low byte
        jmp   main

; txbits: shift out the top r2 bits of r0, MSB first. On entry SK is low
; and the last deadline is the SK fall (or the SETT before the CE rise).
; Returns after the last SK fall; DI still holds the last bit.
txbits: shl   r0
        wrc   DI                        ; DI changes while SK is low
        waitd 2
        set   SK
        waitd 2
        clr   SK
        djnz  r2, txbits
        ret
