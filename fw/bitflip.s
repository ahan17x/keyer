; Fault injection on a UART line passed through the crossbar (Keyer-N
; crossbar v2, SEMANTICS 18.2, DECISIONS D-071 stage 2 (d)), one thread.
;
; The host passes the UART line SRC (an input pin 0-15, here the uio pad
; another tile transmits on) through to FLIP, a uo pin this tile owns
; alone, with PASS's XOR bit set: FLIP shows SRC two cycles late (18.1),
; inverted in exactly the cycles in which this tile drives FLIP to 1. The
; thread reads SRC two cycles late as well (5.2), so it sees the line with
; the timing FLIP shows it. It drives FLIP high for exactly one data bit's
; period and then low: on FLIP that bit is inverted and nothing else is.
;
; Host protocol (inbox): FRAMES, BIT. The thread lets FRAMES frames pass
; (0: the next one), inverts data bit BIT (0 = LSB) of the one after, and
; waits for the next pair. FLIP is low (no change) the rest of the time.
;
; Timing. BAUD_DIV is the transmitter's (fw/uart.s), at least 32. From the
; slot that sees the start edge, a period shortened by ADJ cycles reaches
; data bit 0, then one SETT r1 grid of whole periods; SET and CLR both come
; 8 cycles after a grid tick. With BAUD_DIV even, the transmitter's edges
; all fall on cycles of one parity and FLIP is high for exactly the bit's
; BAUD_DIV cycles (ADJ = 20 makes it exact). With BAUD_DIV odd (521, the
; default at 60 MHz) the two grids drift by a cycle per bit against the
; slots, and the window is BAUD_DIV - 1 to BAUD_DIV + 1 cycles, each end
; within 2 cycles of the bit's edge: at most a sliver of a neighbouring
; bit, which a mid-bit sampler never sees. tools/test_fw_xbar_v2.py checks
; both.

.equ CLK_HZ, 60000000   ; default the hardened clock (D-066); keyerasm -D sets another (D-063)
.equ BAUD, 115200
.equ BAUD_DIV, (CLK_HZ + BAUD / 2) / BAUD
.assert BAUD_DIV >= 32, "bitflip.s: BAUD_DIV below 32"
.equ ADJ, 20
.equ SRC, uio0
.equ FLIP, uo3

init:
        ldw   r1, BAUD_DIV
        ldw   r4, BAUD_DIV - ADJ
        clr   FLIP
cmd:
        pop   r2                ; frames to let pass
        pop   r3                ; data bit to invert
skip:
        wtf   SRC               ; a start bit begins
        cmpi  r2, 0
        beq   hit
        sett  r1
        waitd 9                 ; into this frame's stop bit
        dec   r2
        bra   skip
hit:
        sett  r4                ; to data bit 0, less the slots up to the SET
        waitd 1
        sett  r1                ; grid: whole bit periods
        inc   r3                ; r3 = BIT + 1 passes through bits
        nop                     ; bit 0 takes the same path length as the others
bits:
        djnz  r3, more
        set   FLIP              ; 8 cycles after tick BIT
        waitd 1
        nop
        nop
        clr   FLIP              ; 8 cycles after tick BIT + 1
        bra   cmd
more:
        waitd 1
        bra   bits
