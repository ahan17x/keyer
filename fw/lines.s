.equ CLK_HZ, 50000000
; lines.s: the bench's line check (BENCH 8.1, after W13). Every output Keyer
; can drive toggles at a rate of its own, so one AD3 recording shows which
; wire is on which pin: a wire on the wrong pin toggles at the wrong rate,
; a loose one not at all.
;
; One tick is T = CLK_HZ / 40000 cycles (25 us). r0 counts ticks; uio[i]
; carries bit i of the count (it changes every 2^i ticks), uo2 to uo7
; carry bits 8 to 13. uo0 and uo1 (the host's) are never written; the ui
; pins are inputs and nothing here drives them.
;
; Host interface: none. It runs until the host stops it.

.equ T, CLK_HZ / 40000

start:
        LDI     r1, 255
        OUTOE   r1              ; every uio pin drives (push-pull, the reset mode)
        LDI     r0, 0
        LDW     r7, T
        SETT    r7
tick:
        WAITD   1
        INC     r0
        OUTB    r0              ; uio[i] = bit i
        MOV     r1, r0
        SWAP    r1              ; bits 8 to 15 in the low byte
        OUTR    18, r1          ; uo2 = bit 8
        SHR     r1
        OUTR    19, r1          ; uo3 = bit 9
        SHR     r1
        OUTR    20, r1          ; uo4 = bit 10
        SHR     r1
        OUTR    21, r1          ; uo5 = bit 11
        SHR     r1
        OUTR    22, r1          ; uo6 = bit 12
        SHR     r1
        OUTR    23, r1          ; uo7 = bit 13
        BRA     tick
