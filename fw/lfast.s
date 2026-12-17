; lfast.s -- LFAST (Zipwire) transmitter, low-speed mode, 5 Mbit/s, on Keyer.
;
; What it does: thread 0 takes frames from its inbox and sends each on TXP as
;   NRZ, most significant bit first (K41.9): the sync word A84Bh (K41.4), the
;   header byte H unchanged (K41.5, K41.6), the N payload bytes, then one
;   sleep bit 0 (K41.7: no sleep request). TX is low before every frame and
;   after its sleep bit (K41.8), so a frame starts with a rising edge and
;   ends low. After the sleep bit has ended (one more bit time later) H is
;   pushed to the outbox; then TX stays low for 16 more bit times before the
;   next frame can start (gap >= 17 bit times after the sleep bit, rule 2;
;   K41.15, K41.16).
; Pins: TXP on uo5 (pin 21), push-pull, 1 = high. TXN is not emitted (K41.12).
;   No other pin is used. uo5 is 0 from reset (idle) and is never written 1
;   outside a frame.
; Host interface (thread 0 only):
;   inbox  per frame: H, then N payload bytes, N from H bits 7:5 (K41.5):
;          000 -> 1, 001 -> 4, 010 -> 8, 011 -> 12. Frames follow each other.
;   outbox one byte per frame: H, pushed after that frame's sleep bit ended.
; Timing: bit time P = CLK_HZ / 5000000 cycles (K41.1, K41.2, K41.3; 12 at
;   60 MHz, 10 at 50 MHz). SETT P at the start of each frame, then WAITD 1
;   before every bit write with the write in the slot right after it, so
;   every edge of a frame is exactly k * P cycles after its first edge
;   (rule 1; K41.11, K41.14).
; Limits: CLK_HZ must be a multiple of 5 MHz with P even and 10 <= P <= 254
;   (the bit loop needs 5 slots per bit; an odd P would put the ticks on
;   alternating slot phases). H bits 7:5 above 011 are not supported (never
;   sent). Payload bytes after H must be in the inbox by the time they are
;   needed (the byte after the current one is popped during the current
;   byte); an inbox that runs dry mid-frame stretches a bit and breaks the
;   frame. The 320 Mbit/s mode is not supported.
; Facts relied on: K41.1, K41.2, K41.3, K41.4, K41.5, K41.6, K41.7, K41.8,
;   K41.9, K41.11, K41.12, K41.14, K41.15, K41.16.
;
; Registers: r0 shift register (bit to send leaves at bit 15 into C),
;   r1 next byte << 8, r2 byte counter, r3 H, r4 sync bit counter, r7 P.

        .equ CLK_HZ, 60000000
        .equ BITRATE, 5000000
        .equ P, CLK_HZ / BITRATE
        .equ TX, 21                       ; uo5
        .assert CLK_HZ % BITRATE == 0, "CLK_HZ must be a whole multiple of 5 MHz"
        .assert P % 2 == 0, "bit time must be an even number of cycles"
        .assert P >= 10, "bit loop needs 5 slots per bit (CLK_HZ >= 50 MHz)"
        .assert P <= 254, "bit time must fit LDI"

start:
        CLR   TX                          ; idle low (already 0 from reset: invisible)
        LDI   r7, P
frame:
        POP   r3                          ; H
        MOV   r2, r3
        SHR   r2
        SHR   r2
        SHR   r2
        ANDI  r2, 0x1C                    ; (H[7:5]) * 4 -> 0, 4, 8, 12
        BNE   have_n
        LDI   r2, 1                       ; 000 -> 1 byte
have_n:
        MOV   r1, r3
        SWAP  r1                          ; r1 = H << 8, the first byte after the sync
        LDW   r0, 0xA84B                  ; sync word
        LDI   r4, 15
        SETT  r7                          ; NOW = DEADLINE = 0, ticks every P cycles
        SHL   r0                          ; C = first sync bit (1)
; sync bits 1..15
sync:
        WAITD 1
        WRC   TX
        SHL   r0
        DJNZ  r4, sync                    ; bound 15
; sync bit 16, then load H
        WAITD 1
        WRC   TX
        MOV   r0, r1
        SHL   r0                          ; C = H bit 7
; H and payload bytes 1..N-1: each pops the byte that follows it
byte:
        WAITD 1
        WRC   TX                          ; bit 7
        POP   r1                          ; next byte
        SWAP  r1
        SHL   r0
        WAITD 1                           ; timing: the POP above finds the byte waiting (host feeds 64 cycles a byte, line uses 80 or 96); an empty inbox here breaks the frame anyway
        WRC   TX                          ; bit 6
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 5
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 4
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 3
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 2
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 1
        DJNZ  r2, more                    ; bound 12
        BRA   lastpop                     ; this was the last byte that pops
more:
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 0
        MOV   r0, r1
        SHL   r0                          ; C = bit 7 of the next byte
        BRA   byte                        ; bound 12
lastpop:
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 0
        MOV   r0, r1
        SHL   r0                          ; C = bit 7 of the last payload byte
; last payload byte: no pop
        WAITD 1
        WRC   TX                          ; bit 7
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 6
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 5
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 4
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 3
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 2
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 1
        SHL   r0
        WAITD 1
        WRC   TX                          ; bit 0
; sleep bit 0 (K41.7), then idle low
        WAITD 1
        CLR   TX                          ; sleep bit: 0 = no sleep request
        WAITD 2                           ; sleep bit ended one tick ago
        PUSH  r3                          ; report H
        WAITD 15                          ; timing: PUSH blocks only if the host leaves the outbox full; the gap only grows
        JMP   frame
