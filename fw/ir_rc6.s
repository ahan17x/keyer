; ir_rc6.s: Philips RC-6 mode 0 infrared transmitter (Keyer, thread 0).
;
; What it does
;   Thread 0 takes key presses from its inbox, 3 bytes each (control,
;   address, command), and sends each as one RC-6 mode 0 frame: leader
;   (mark 6t, space 2t), start bit 1, mode bits 0 0 0, the toggle bit T as a
;   double-length trailer bit (2t + 2t), address and command, 8 bits each,
;   MSB first. Bit coding: "1" = mark then space, "0" = space then mark.
;   Frames are sent in inbox order; after a frame's last half-bit has ended
;   the frame's command byte is pushed to the outbox, then a signal-free gap
;   of GAP_T = 20 t follows before the next frame's leader can start.
;
; Pins
;   uo5 (pin 21): envelope, active high (1 = mark). 0 from reset, between frames.
;   uo6 (pin 22): LED drive: 36 kHz carrier in every mark, 0 in every space.
;   No other pin is written (uo7 stays 0). Thread 1 is not used.
;
; Host interface
;   Inbox 0: per frame `control`, `address`, `command`. control bit 0 = T,
;   bits 7:1 ignored. Up to 5 frames (15 bytes) may be queued at once.
;   Outbox 0: the frame's `command` byte, one per frame, pushed after the
;   frame ends and before the next leader.
;
; Timing
;   The thread timer ticks every TICK = round(CLK_HZ / 108000) cycles, a
;   third of a carrier period (556 cycles at 60 MHz, 463 at 50 MHz). A
;   carrier period is 3 ticks: uo6 high for 1 tick, low for 2 (33 % duty,
;   K1.10). t = 16 carrier periods = 48 ticks (K1.3): 26688 cycles at
;   60 MHz (+0.08 %), 22224 at 50 MHz (+0.01 %). Every uo5 edge and every
;   uo6 rising edge comes a fixed 1 or 2 slots after a tick (WAITD), so the
;   carrier runs on without a seam across half-bit boundaries. A mark of
;   n t carries exactly 16n carrier pulses, the first one starting 2 cycles
;   after the uo5 rising edge; uo6 falls 2 ticks before the mark ends.
;   Gap: the next leader starts 20 t + 3 ticks (+ a few slots) after the end
;   of a frame when its bytes are already waiting (judge window 18 t..22 t).
;
; Limits
;   Clocks: any CLK_HZ for which TICK fits 16 bits and the carrier stays
;   within 0.5 % of 36 kHz (asserted below); checked at 60 and 50 MHz.
;   If the host leaves 16 commands unread, PUSH blocks after a frame (in
;   the gap, with both pins low); the gap is then longer, never shorter.
;   Only RC-6 mode 0 (16-bit address+command); bits 7:1 of control ignored.
;
; Facts relied on (TASK.md): K1.2 (36 kHz carrier), K1.3 (t = 16 carrier
; periods), K1.4 (leader 6t + 2t), K1.5 (bit coding), K1.6 (start bit 1,
; mode 000), K1.7 (toggle as double-length trailer), K1.8 (address,
; command, MSB first), K1.9 (signal-free time at least 6t), K1.10 (duty
; 25 % to 50 %), K1.14 (sigrok ir_rc6: the 18t..22t gap). K1.13 is
; unverified (the judge's 1 % tolerances); it is only the target here.

        .equ CLK_HZ, 60000000

        .equ CARRIER_HZ, 36000
        .equ TICKS_PER_CARRIER, 3                ; 1 tick high, 2 ticks low
        .equ TICK, (CLK_HZ + CARRIER_HZ * TICKS_PER_CARRIER / 2) / (CARRIER_HZ * TICKS_PER_CARRIER)
        .equ PER_T, 16                           ; carrier periods per t (K1.3)
        .equ GAP_T, 20                           ; signal-free time after a frame, in t
        .equ GAP_TICKS, GAP_T * PER_T * TICKS_PER_CARRIER
        .equ GAP_CHUNK, GAP_TICKS / 4

        .assert TICK <= 65535, "timer period does not fit 16 bits"
        .assert TICK * TICKS_PER_CARRIER * CARRIER_HZ * 200 <= CLK_HZ * 201, "carrier more than 0.5 % slow"
        .assert TICK * TICKS_PER_CARRIER * CARRIER_HZ * 200 >= CLK_HZ * 199, "carrier more than 0.5 % fast"
        .assert GAP_CHUNK * 4 == GAP_TICKS, "gap not a multiple of 4 ticks"
        .assert GAP_CHUNK <= 255, "gap chunk too long for WAITD"
        .assert 6 * PER_T <= 255, "leader too long for LDI"

        .equ ENV, uo5                            ; envelope
        .equ LED, uo6                            ; modulated LED drive

; Registers: r0 level of the current half-bit, r1 carrier periods left,
; r2 address:command, r3 command, r4 bits to send (MSB first), r5 bit
; count, r6 carrier periods per half-bit, r7 saved return address.

        .org 0
start:
        CLR ENV
        CLR LED
frame:
        POP r4                  ; control
        POP r2                  ; address
        POP r3                  ; command
        SWAP r2
        OR r2, r3               ; r2 = address << 8 | command
        ANDI r4, 1              ; T
        ORI r4, 0x10            ; bits 4..0 = start 1, mode 0 0 0, T
        SWAP r4
        SHL r4
        SHL r4
        SHL r4                  ; bits 15..11 = 1 0 0 0 T
        LDW r0, TICK
        SETT r0                 ; frame grid starts here; first edge 2 ticks on
        LDI r0, 1
        LDI r1, 6 * PER_T
        CALL emit               ; leader mark 6t (K1.4)
        LDI r0, 0
        LDI r1, 2 * PER_T
        CALL emit               ; leader space 2t
        LDI r5, 4
        LDI r6, PER_T
        CALL sendbits           ; start bit 1, mode bits 0 0 0 (K1.6)
        LDI r5, 1
        LDI r6, 2 * PER_T
        CALL sendbits           ; trailer bit T, 2t + 2t (K1.7)
        MOV r4, r2
        LDI r5, 16
        LDI r6, PER_T
        CALL sendbits           ; address, command, MSB first (K1.8)
        LDI r0, 0
        LDI r1, 1
        CALL emit               ; uo5 = 0 at the end of the last half-bit
        PUSH r3                 ; command to the outbox (blocks only if 16 unread)
        LDW r4, TICK
        SETT r4                 ; gap timed from here
        WAITD GAP_CHUNK
        WAITD GAP_CHUNK
        WAITD GAP_CHUNK
        WAITD GAP_CHUNK
        JMP frame

; sendbits: send r5 bits from the top of r4, each as two half-bits of r6
; carrier periods ("1" = mark, space; "0" = space, mark, K1.5).
sendbits:
        RDLR r7
sb_loop:
        LDI r0, 0
        SHL r4
        RCL r0                  ; r0 = bit
        MOV r1, r6
        CALL emit               ; first half: the bit's level
        XORI r0, 1
        MOV r1, r6
        CALL emit               ; second half: the inverse
        DJNZ r5, sb_loop
        JMPR r7

; emit: r1 carrier periods at level r0. Each period starts at a tick: uo5
; is written with the level, uo6 goes to the level for 1 tick, then 0 for
; 2 ticks. Returns 1 tick into the last period, leaving the caller 2 ticks
; to prepare the next half-bit.
emit:
        WAITD 2                 ; end of the previous period
        OUTR ENV, r0
        OUTR LED, r0
        WAITD 1
        CLR LED
        DJNZ r1, emit
        RET
