; The fault matrix's helper (docs/faults.md; crossbar v2, SEMANTICS 18.2):
; one thread waits for the first change of SRC, then a delay set by the
; host, then does one thing and halts.
;
; Tile 1 runs it to flip: the host passes the line under test through to
; uio pins this tile owns, with PASS's XOR bit set on the flipped copies.
; ACT 0 writes MASK to the uio pins with one OUTB (every flipped copy at
; once, in the same cycle: a differential pair stays a pair), holds it for
; W cycles, then writes 0. On those pins the line is inverted for exactly
; those cycles; nothing else changes.
;
; Tile 2 runs it to record: ACT 1 arms this tile's capture engine (CAPC,
; docs/CAPTURE.md) as the host configured it, trigger mask 0, so recording
; starts at once. The thread then halts, which leaves the memory port's
; slots to the engine (CAPTURE.md 1: capture runs in a stopped thread's
; slots).
;
; Pins: SRC is an input pin 0-15 (-D SRC=n): the source pad of the pass-
; through, which this tile reads two cycles late (isa.md 1), as the crossbar
; does (18.1). Outputs: uio 0-3 (OUTB; the host's OWN gives this tile only
; the pins it flips).
;
; Host interface (thread 0 inbox), nine bytes:
;   ACT     0 flip, 1 arm the capture
;   MASK    the uio pins to invert (ACT 0)
;   P1 P0   first-stage timer period, cycles (16 bits, high byte first)
;   K       first-stage ticks (0: no first stage)
;   R1 R0   second-stage period, cycles (16 bits, at least 16)
;   W1 W0   flip width, cycles (16 bits, at least 16; ACT 0)
; The action comes P * K + R cycles, plus a fixed overhead, after the slot
; that observes SRC's first edge; the harness (tools/faults.py) measures
; the overhead and corrects R. Slots fall every second cycle (two threads,
; isa.md 1), so the action lands within one cycle of the cycle asked for.
; No outbox traffic.

.equ CLK_HZ, 60000000   ; unused: every delay is in cycles, from the host
.equ SRC, 14

init:
        ldi   r0, 0
        outb  r0                ; flipped copies unchanged
        pop   r1                ; ACT
        pop   r7                ; MASK
        pop   r2
        swap  r2
        pop   r3
        or    r2, r3            ; P
        pop   r4                ; K
        pop   r5
        swap  r5
        pop   r3
        or    r5, r3            ; R
        pop   r6
        swap  r6
        pop   r3
        or    r6, r3            ; W
        rdc   SRC
        bcs   high
        wtr   SRC
        bra   go
high:
        wtf   SRC
go:
        cmpi  r4, 0
        beq   second
        sett  r2
ticks:
        waitd 1
        djnz  r4, ticks
second:
        sett  r5
        waitd 1
        cmpi  r1, 0
        bne   record
        outb  r7                ; invert
        sett  r6
        waitd 1
        outb  r0                ; restore
        halt
record:
        ldi   r3, 1
        capc  r3                ; arm
        halt
