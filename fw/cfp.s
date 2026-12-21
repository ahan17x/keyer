; cfp.s: Keyer as the MDIO management interface of a CFP optical module
; (IEEE 802.3 Clause 45 MDIO slave, KT38.1).
;
; What it does. Thread 0 follows the host's MDC: it samples MDIO on every
; MDC rising edge, finds a frame by its ST bit (the first 0 after the
; preamble ones, KT38.2-KT38.5), reads OP, PRTAD and DEVAD, and then counts
; the last 18 bit times (TA and the 16-bit field) of every frame, its own
; or not. A frame to its port (inbox byte 0) and DEVAD 1 (KT38.9, KT38.10):
;   - OP 11 read or 10 post-read-increment read: it pops the next two inbox
;     bytes, leaves TA bit 46 released, drives 0 for TA bit 47 and then
;     D15..D0 (high byte first) after the rising edges of bits 47-62, and
;     releases MDIO after bit 63's rising edge (KT38.14); it then pushes the
;     OP byte to the outbox.
;   - OP 00 address or 01 write: it samples the 16-bit field and pushes the
;     OP byte, then the field high byte, then the low byte.
; Any other frame (other port, or DEVAD other than 1): nothing pushed,
; nothing popped, MDIO not driven. It does not track register addresses
; (KT38.19): the host queues the read words in order.
;
; Pins. MDC: ui[3], pin 11, input (KT38.6). MDIO: uio[4], pin 4, open
; drain (OD 4: CLR drives low, SET releases; the bus is pulled up,
; KT38.15). No other pin is used.
;
; Host interface. Inbox (thread 0): byte 0 = port address 0-31, then two
; bytes (D15..D8, D7..D0) per read to this module, in order. Outbox: per
; frame to this module, the OP byte 0-3 (first OP bit = bit 1); for OP 0
; and 1 followed by the field high byte and low byte.
;
; Timing (KT38.12). Every drive change is the instruction right after the
; WTR that sees the MDC rising edge: 5 or 6 cycles after MDC is high on
; the pad, at any clock (limit 300 ns = 18 cycles at 60 MHz, 15 at 50 MHz).
; MDIO is only driven after the rising edges of bits 46-63 of a read to
; this module and is released after bit 63's; it is never touched before
; the first MDC edge (OD on a pin that reset left released changes no
; drive).
;
; Limits. It follows MDC and uses no timer, so it needs no time constant;
; CLK_HZ is defined for the build rule only. It needs at most 9 slots
; (18 cycles) between two MDC rising edges, so an MDC period of at least
; 20 cycles: 400 ns (KT38.13) at 50 MHz and above. It assumes exactly the
; frame format of KT38.2-KT38.5 (ST = 00, 64 bits); it does not check the
; preamble length or the ST and TA bits. A read with fewer than two bytes
; in the inbox waits in POP (the host queues them in advance); the outbox
; must be drained by the host (PUSH waits when it is full).
;
; Facts relied on: KT38.1-KT38.15, KT38.18, KT38.19 as stated in TASK.md.

        .equ CLK_HZ, 60000000       ; not used: the module follows MDC
        .equ MDC, 11                ; ui[3]
        .equ MDIO, 4                ; uio[4]

start:  OD    MDIO                  ; open drain, released (already released at reset)
        POP   r1                    ; port address (PRTADR pins, KT38.10)
        ANDI  r1, 31
        SHL   r1
        SHL   r1
        SHL   r1
        SHL   r1
        SHL   r1
        ORI   r1, 1                 ; r1 = PRTAD << 5 | DEVAD 1

; Preamble: ones until the first 0, which is ST bit 32.
hunt:   WTR   MDC
        BP1   MDIO, hunt
        LDI   r0, 0                 ; PRTAD << 5 | DEVAD
        LDI   r3, 0                 ; OP
        LDI   r2, 10
        WTR   MDC                   ; bit 33: ST second 0
        WTR   MDC                   ; bit 34: OP first bit
        RDC   MDIO
        RCL   r3
        WTR   MDC                   ; bit 35: OP second bit
        RDC   MDIO
        RCL   r3
hdr:    WTR   MDC                   ; bits 36-45: PRTAD, DEVAD, MSB first
        RDC   MDIO
        RCL   r0
        DJNZ  r2, hdr
        CMP   r0, r1
        BNE   other
        CMPI  r3, 2
        BCC   read                  ; OP 10 or 11

; Address (OP 00) or write (OP 01) to this module: sample the field.
        WTR   MDC                   ; bit 46: TA
        WTR   MDC                   ; bit 47: TA
        LDI   r2, 16
wdat:   WTR   MDC                   ; bits 48-63: D15..D0
        RDC   MDIO
        RCL   r4
        DJNZ  r2, wdat
        PUSH  r3                    ; OP
        SWAP  r4
        PUSH  r4                    ; field high byte
        SWAP  r4
        PUSH  r4                    ; field low byte
        BRA   hunt

; Read (OP 11) or post-read-increment read (OP 10) to this module.
read:   WTR   MDC                   ; bit 46: TA, not driven
        CLR   MDIO                  ; drive 0 for TA bit 47
        POP   r4                    ; D15..D8
        POP   r5                    ; D7..D0
        SWAP  r4
        OR    r4, r5
        LDI   r2, 16
rdat:   SHL   r4                    ; C = next bit, D15 first
        WTR   MDC                   ; bits 47-62
        WRC   MDIO                  ; drive the bit sampled at the next edge
        DJNZ  r2, rdat
        WTR   MDC                   ; bit 63
        SET   MDIO                  ; release
        PUSH  r3                    ; OP
        BRA   hunt

; Any other frame: let its last 18 bits (TA and field) go by.
other:  LDI   r2, 18
oskip:  WTR   MDC                   ; bits 46-63
        DJNZ  r2, oskip
        BRA   hunt
