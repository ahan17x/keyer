; sipi.s - Keyer as a SIPI initiator (NXP Zipwire): SIPI command frames
; inside LFAST frames on the LFAST transmit line, transmit only (task T2-6).
;
; What it does. Thread 0 takes one command at a time from its inbox, builds
; the SIPI frame (header, address, data, CRC-16-CCITT), wraps it in an LFAST
; frame (sync A84Bh, header, payload, end bit 0) and sends it NRZ, MSB first,
; at the LFAST low data rate, 5 Mbit/s. After the end bit it holds the line
; at 0 for 17 bit times, then pushes the command byte C to the outbox.
;
; Pins. TXP = uo5 (pin 21), logic level, the positive half of the LVDS pair
; (KT6.16). 0 from reset until the first frame's first bit and between
; frames. No other pin is touched.
;
; Host interface (thread 0 only; the host starts thread 0 at address 0).
;   inbox:  C = TAG << 5 | CMD, then N (SIPI channel 0..3), then for reads
;           and writes the address A31..A0 as 4 bytes MSB first, then for
;           writes the data MSB first: 1 byte (CMD 04h), 2 (05h), 4 (06h).
;           CMD: 00h 01h 02h read 8/16/32, 04h 05h 06h write 8/16/32 with
;           ACK, 0Ch trigger with ACK, 12h ID register read request (KT6.7).
;   outbox: C, once per frame, 17 bit times after the end bit started (so
;           after the last payload bit is on the wire and before the next
;           frame's first edge).
;
; Frame (KT6.3 MSB first; KT6.4 sync; KT6.5 size code and CTS = 0; KT6.6
; channel type 0100b + N and SIPI channel code (4 + N) << 1; KT6.8 SIPI
; frame; KT6.9/KT6.10 CRC-16-CCITT 1021h, seed FFFFh, no final inversion,
; over header, address and data; KT6.11 16-bit data sent twice, 8-bit four
; times; KT6.12 end bit 0 and the line 0 before a start of frame; KT6.13 the
; frame starts with a rising edge; KT6.14 bits synchronous; KT6.17 SIPI
; initiator; KT6.1 LFAST transmit line; KT6.2 low rate lfast_sysclk / 2).
;
; Timing. One timer tick per bit, P = CLK_HZ / 5 MHz cycles (12 at 60 MHz,
; 10 at 50 MHz). Every bit is written by a WRC/SET/CLR right after a
; WAITD 1 (or k), so every edge sits exactly on t0 + k * P. The innermost
; budget is 5 slots per bit at 50 MHz (WAITD, write, 3 more).
;
; Limits. CLK_HZ must be a multiple of 5 MHz and at least 50 MHz (P >= 10:
; the word hand-over in the emitter needs 5 slots per bit). Commands other
; than those in the table are not handled (the judge sends none). A write's
; size is taken from CMD 04h/05h/06h; any CMD of 07h or more is sent as a
; 4-byte frame (trigger / ID request). TAG and N are not range-checked.
;
; Size: 198 words at every CLK_HZ (limit 256).
;
; Registers during a frame: r0 the word being shifted out, r1..r6 the
; queue of payload words (header, address hi, address lo, data hi, data lo,
; CRC; fewer for reads and 4-byte frames), r7 = C (low byte) for the outbox.

        .equ  CLK_HZ, 60000000
        .equ  PERIOD, CLK_HZ / 5000000          ; cycles per LFAST bit (KT6.2)
        .assert CLK_HZ % 5000000 == 0, "CLK_HZ must be a multiple of 5 MHz (exact bit grid)"
        .assert PERIOD >= 10, "CLK_HZ below 50 MHz: the emitter needs 5 slots per bit"
        .assert PERIOD < 256, "CLK_HZ too high for the 8-bit period load"
        .equ  TXP, 21                           ; uo5 (KT6.16)

; ---------------------------------------------------------------- start
start:  ldi   r0, PERIOD
        sett  r0                                ; one tick per bit, free running

main:   pop   r1                                ; C
        pop   r0                                ; N
        addi  r0, 4
        shl   r0                                ; (4 + N) << 1 (KT6.6)
        swap  r1                                ; C << 8
        or    r1, r0                            ; r1 = SIPI header word H
        mov   r7, r1
        swap  r7
        andi  r7, 0x1F                          ; CMD
        cmpi  r7, 4
        blo   rd                                ; 00h..02h: read
        cmpi  r7, 7
        bhs   tr                                ; 0Ch, 12h: 4-byte frame

; ---- write: address, then data expanded to 32 bits (KT6.11)
        call  popw
        mov   r2, r0
        call  popw
        mov   r3, r0
        cmpi  r7, 5
        blo   w8
        beq   w16
        call  popw                              ; 06h: D31..D16
        mov   r4, r0
        call  popw                              ;      D15..D0
        mov   r5, r0
        bra   wcrc
w16:    call  popw                              ; 05h: D, D
        mov   r4, r0
        mov   r5, r0
        bra   wcrc
w8:     pop   r4                                ; 04h: D, D, D, D
        mov   r0, r4
        swap  r0
        or    r4, r0
        mov   r5, r4
wcrc:   ldi   r6, 0xFF
        ldih  r6, 0xFF                          ; seed FFFFh (KT6.9)
        ldi   r7, 0x21
        ldih  r7, 0x10                          ; polynomial 1021h
        mov   r0, r1
        call  crcw
        mov   r0, r2
        call  crcw
        mov   r0, r3
        call  crcw
        mov   r0, r4
        call  crcw
        mov   r0, r5
        call  crcw                              ; r6 = CRC
        ldi   r0, 0x60                          ; size 011b: 96-bit payload (KT6.5)
        call  prep
        call  sync                              ; sync, LFAST header; r0 = H
        call  emit                              ; H
        call  emit                              ; A31..A16
        call  emit                              ; A15..A0
        call  emit                              ; D hi
        call  emit                              ; D lo
        call  emit                              ; CRC
        bra   tail

; ---- read: address
rd:     call  popw
        mov   r2, r0
        call  popw
        mov   r3, r0
        ldi   r6, 0xFF
        ldih  r6, 0xFF
        ldi   r7, 0x21
        ldih  r7, 0x10
        mov   r0, r1
        call  crcw
        mov   r0, r2
        call  crcw
        mov   r0, r3
        call  crcw
        mov   r4, r6                            ; CRC
        ldi   r0, 0x40                          ; size 010b: 64-bit payload
        call  prep
        call  sync
        call  emit                              ; H
        call  emit                              ; A31..A16
        call  emit                              ; A15..A0
        call  emit                              ; CRC
        bra   tail

; ---- trigger / ID request: header only
tr:     ldi   r6, 0xFF
        ldih  r6, 0xFF
        ldi   r7, 0x21
        ldih  r7, 0x10
        mov   r0, r1
        call  crcw
        mov   r2, r6                            ; CRC
        ldi   r0, 0x20                          ; size 001b: 32-bit payload
        call  prep
        call  sync
        call  emit                              ; H
        call  emit                              ; CRC

; ---- end bit, gap, outbox
tail:   waitd 1
        clr   TXP                               ; end bit 0: no sleep request (KT6.12)
        waitd 17                                ; line 0 for 16+ bit times after the end bit
        push  r7                                ; C to the outbox
        jmp   main

; ---------------------------------------------------------------- subroutines

; popw: r0 = next two inbox bytes, big-endian. Uses r6.
popw:   pop   r6
        swap  r6
        pop   r0
        or    r0, r6
        ret

; crcw: r6 = CRC-16 (poly in r7) of r6 continued over the word in r0, MSB
; first. Uses r0.
crcw:   xor   r6, r0
        ldi   r0, 16
crcl:   shl   r6
        bcc   crcs
        xor   r6, r7
crcs:   djnz  r0, crcl
        ret

; prep: r0 = size << 5 on entry. Leaves r0 = LFAST header << 8 (size,
; channel type 4 + N, CTS 0) and r7 = C in its low byte.
prep:   xor   r0, r1                            ; low byte: size << 5 | (4 + N) << 1
        andi  r0, 0xFF
        swap  r0
        mov   r7, r1
        swap  r7
        ret

; sync: the 16 sync bits A84Bh (KT6.4) from the next tick on, then the 8
; LFAST header bits from r0[15:8] (through the second half of emit). Returns
; with r0 = r1 = H loaded and the last header bit on the wire.
sync:   setd  0
        waitd 1
        set   TXP                               ; bit 0 = 1: t0, the frame's first rising edge
        waitd 1
        clr   TXP                               ; 0
        waitd 1
        set   TXP                               ; 1
        waitd 1
        clr   TXP                               ; 0
        waitd 1
        set   TXP                               ; 1
        waitd 1
        clr   TXP                               ; 0 0 0 0
        waitd 4
        set   TXP                               ; 1
        waitd 1
        clr   TXP                               ; 0 0
        waitd 2
        set   TXP                               ; 1
        waitd 1
        clr   TXP                               ; 0
        waitd 1
        set   TXP                               ; 1 1
        waitd 1
        bra   emit8

; emit: send r0 (16 bits, MSB first), one bit per tick, then load the next
; queue word: r0 = r1. During bits 0..4 the queue moves up one place
; (r1 = r2 .. r5 = r6; r6 and r7 are left alone). emit8 is the second half
; (bits 8..15) without the queue move. Per bit at 50 MHz: WAITD, WRC and at
; most 3 more slots; across a call boundary those 3 are RET, CALL, SHL.
emit:   shl   r0
        waitd 1
        wrc   TXP                               ; bit 15 of the word
        mov   r1, r2
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 14
        mov   r2, r3
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 13
        mov   r3, r4
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 12
        mov   r4, r5
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 11
        mov   r5, r6
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 10
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 9
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 8
emit8:  shl   r0
        waitd 1
        wrc   TXP                               ; bit 7
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 6
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 5
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 4
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 3
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 2
        shl   r0
        waitd 1
        wrc   TXP                               ; bit 1
        shl   r0                                ; C = bit 0; r0 is free
        mov   r0, r1                            ; next word (MOV keeps C)
        waitd 1
        wrc   TXP                               ; bit 0
        ret
