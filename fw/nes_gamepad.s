; nes_gamepad.s: Keyer as the NES standard controller (a 4021 shift
; register, KT1.6). A console latches the pad and clocks out 8 button bits.
;
; What it does. On each LATCH rise the state byte S is loaded (the next
; inbox byte if one is waiting, else S is kept; 0xFF before the first
; byte) and bit 7 of S is driven on DATA. After the k-th rising CLK edge
; (k = 1..7) DATA carries bit 7-k of S; after the 8th it is low until the
; next LATCH rise (the 4021's grounded serial input). Falling CLK edges
; change nothing. Bit order of S: 7 A, 6 B, 5 Select, 4 Start, 3 Up,
; 2 Down, 1 Left, 0 Right; a 0 bit is a pressed button (KT1.3, KT1.4,
; KT1.7, KT1.8, KT1.11).
;
; Pins. LATCH in  = ui3 (pin 11), the console's OUT.
;       CLK in    = ui4 (pin 12), idle high.
;       DATA out  = uo5 (pin 21), push-pull.
; Only thread 0 runs.
;
; Host interface. Thread 0's inbox: state bytes, one consumed per latch
; (a queue is played one byte per read; a single byte stays until
; replaced). Thread 0's outbox: S, pushed once per latch right after it is
; loaded (dropped if the outbox is full).
;
; How. Between reads the thread polls LATCH (level) and the inbox in a
; two-instruction loop; at most one inbox byte is popped per latch, into
; r1, and the bit to drive at the LATCH rise is precomputed in C. At the
; rise only WRC runs before DATA moves. For each CLK rise the next bit is
; shifted into C before the WTR, so only WRC follows the edge.
;
; Timing (KT1.5: DATA must settle within 320 ns of the edge, i.e.
; floor(320e-9 * CLK_HZ) cycles, 19 at 60 MHz, 16 at 50 MHz). Pin reads
; lag the pad by 2 cycles; a slot is 2 cycles; a pin write shows one cycle
; after its slot. CLK rise: WTR completes 2 or 3 cycles after the pad
; edge, WRC in the next slot: DATA moves 5 or 6 cycles after the edge.
; LATCH rise: the polling loop is 4 cycles long, so DATA moves 4 to 8
; cycles after it. LAT_MAX below is that worst case; the .assert refuses
; a clock too slow for it (below 25 MHz). There is no timer and no WAITD:
; the console sets every rate (KT1.9, KT1.10 unverified: console minima
; LATCH high >= 6 CPU cycles, CLK low >= 1, CLK rise to next fall >= 3,
; 8th CLK rise to next LATCH >= 10, all of 559 ns; the 4021 is static,
; KT1.13, so there are no maxima).
;
; Limits. Assumes the console follows TASK.md: exactly 8 CLK pulses per
; latch, none while LATCH is high, LATCH low between reads, and each inbox
; byte placed at least 10 us before the latch that loads it (a byte that
; arrives within a few cycles of a LATCH rise may be taken at the next
; latch instead). A read cut short (fewer than 8 CLK pulses) would leave
; the thread waiting for the remaining CLK rises. Before the first latch
; DATA is 0; LATCH is polled from cycle 8 after reset, so even a latch at
; cycle 1 is answered within LAT_MAX + 7 cycles (inside the tolerance at
; 50 MHz and above). The decoder sees DATA as SPI MISO, cpol 1, cpha 0, MSB first
; (KT1.1, KT1.1a, KT1.1b); 0x00 is never sent (KT1.2).
;
; Fact ids relied on: KT1.1, KT1.1a, KT1.1b, KT1.2, KT1.3, KT1.4, KT1.5,
; KT1.6, KT1.7, KT1.8, KT1.9, KT1.10 (unverified), KT1.11, KT1.13.

        .equ CLK_HZ, 60000000
        .equ LATCH, 11                  ; ui3
        .equ CLK, 12                    ; ui4
        .equ DATA, 21                   ; uo5
        .equ LAT_MAX, 8                 ; worst edge-to-DATA delay, cycles
        .equ TOL, (CLK_HZ * 32) / 100000000     ; floor(320 ns * CLK_HZ)
        .assert TOL >= LAT_MAX, "CLK_HZ too low: DATA would miss the 320 ns window (KT1.5)"

start:                                  ; reset: registers 0, DATA 0
        LDI r1, 0xFF                    ; S before the first byte
        LDIH r2, 0xFE                   ; r2 = 0xFF << 9
        SETC                            ; C = bit 7 of 0xFF
        BRA idle                        ; first BP1 LATCH runs at cycle 8

reload:                                 ; r2 = S << 9, C = bit 7 of S
        MOV r2, r1
        SWAP r2
        SHL r2
idle:                                   ; may still take one inbox byte
        BP1 LATCH, go
        BFE idle
        POP r1                          ; the inbox is not empty: no block
        MOV r2, r1
        SWAP r2
        SHL r2                          ; C = bit 7 of the new S
        WT1 LATCH                       ; one byte per latch: just wait
go:
        WRC DATA                        ; bit 7 of S, within LAT_MAX cycles
        PUSHNB r1                       ; report S; dropped if outbox full
        LDI r3, 7
bit:
        SHL r2                          ; C = next bit (6 .. 0)
        WTR CLK
        WRC DATA                        ; 5 or 6 cycles after the CLK rise
        DJNZ r3, bit
        WTR CLK                         ; 8th rise: serial input is ground
        CLR DATA
        BRA reload
