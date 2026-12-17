; rc_encode.s: PT2262 remote-control encoder (protocol 33, rc_encode).
;
; What it does. Thread 0 turns each 12-trit code from its inbox into one PT2262
; code frame on DOUT: four code words back to back (K33.4), each the 12 AD bits
; A0..A11 then one sync bit (K33.3). An AD bit is 32 alpha, four pulses high,
; low, high, low: "0" = 4,12,4,12; "1" = 12,4,12,4; "f" = 4,12,12,4 (K33.1).
; The sync bit is 4 alpha high, 124 alpha low (K33.2). alpha = 100 us, the
; timer period CLK_HZ / 10000 (K33.6, K33.7). Trits "0", "1", "f" (K33.10).
;
; Pin. DOUT = uo5 (pin index 21), push-pull output, no other pin is used.
; DOUT is low from reset until the first word, between codes and after the
; last frame (K33.5). Nothing writes a 1 to it before A0's rising edge
; (K33.11: the decoder takes the first edge as the start of A0).
;
; Host interface. Thread 0 inbox: 3 bytes per code, 12 trits of 2 bits, A0 in
; bits 7:6 of the first byte, A3 in bits 1:0, A4..A7 in the second byte,
; A8..A11 in the third. Trit 0 = "0", 1 = "1", 2 = "f" (3, which the host
; never sends, comes out as "f").
; One frame per code. If the next code's three bytes are already in the inbox
; when a frame's last sync bit goes low, its frame follows after exactly the
; 124 alpha sync low. Otherwise the firmware finishes the 124 alpha sync low,
; waits (DOUT low) for the rest of the code, restarts the timer and raises
; DOUT one alpha after the third byte arrives. The outbox is unused.
;
; Timing. Every DOUT write is the instruction right after the WAITD that times
; it, so each edge sits at a fixed offset from a timer tick: pulse lengths are
; exact multiples of alpha (with an even period, as at every clock TASK.md
; names, the tick phase against the thread's slots never moves; an odd one
; would add at most one cycle of jitter per edge). All trit arithmetic
; is done before the WAITD. Longest path between a deadline instruction and
; the next WAITD 4: 18 slots, inside 4 alpha (40 slots at 200 kHz).
;
; Limits. CLK_HZ / 10000 must be 20 to 65535 (checked by .assert): 200 kHz
; to 655 MHz. Words: 86 at any clock (60 and 50 MHz alike).
; The three bytes of a code may arrive with any spacing (a partial code at
; a frame end is waited for after the sync low, then the timer restarts).
;
; Facts relied on (TASK.md): K33.1, K33.2, K33.3, K33.4, K33.5, K33.6, K33.7,
; K33.10, K33.11.

        .equ CLK_HZ, 60000000
        .equ ALPHA, CLK_HZ / 10000      ; timer period: one alpha (100 us)
        .equ DOUT, uo5

        .assert ALPHA <= 65535, "alpha does not fit the 16-bit timer period"
        .assert ALPHA >= 20, "below 200 kHz the arithmetic does not fit 4 alpha"

; Registers: r0 = code trits A0..A7 (A0 in 15:14), r1 = A8..A11 in 15:8,
; r2 = trits of the word not yet sent, r3 = current trit, r4:r5 = code being shifted
; out, r6 = words left in the frame, r7 = ALPHA.

reset:
        clr   DOUT                      ; already 0 at reset; no edge
        ldw   r7, ALPHA
        sett  r7                        ; timer runs from reset (one period everywhere)
newcode:                                ; idle, DOUT low: wait for a code
        pop   r0
n1:     pop   r1
n2:     pop   r2
        call  pack                      ; r0:r1 = code, r6 = 4, first trit in r3
        sett  r7                        ; restart the timer after the host wait
        waitd 1                         ; first edge one alpha later
        set   DOUT
                                        ; fall through to bit

; One AD bit. DOUT has just gone high; r3 = its trit.
bit:
        cmpi  r3, 1
        beq   b_one
        waitd 4                         ; "0" or "f": high 4
        clr   DOUT
        waitd 12                        ; low 12
        set   DOUT
        bra   third
b_one:  waitd 12                        ; "1": high 12
        clr   DOUT
        waitd 4                         ; low 4
        set   DOUT
third:  cmpi  r3, 0
        bne   third_long
        waitd 4                         ; "0": high 4
        clr   DOUT
        call  nexttrit                  ; Z = 1 when the word's 12 trits are sent
        beq   s_after12
        waitd 12                        ; low 12
        set   DOUT
        bra   bit
s_after12:
        waitd 12
        set   DOUT
        bra   sync
third_long:
        waitd 12                        ; "1" or "f": high 12
        clr   DOUT
        call  nexttrit
        beq   s_after4
        waitd 4                         ; low 4
        set   DOUT
        bra   bit
s_after4:
        waitd 4
        set   DOUT

; Sync bit. DOUT has just gone high.
sync:
        dec   r6
        beq   frame_end
        call  wordinit                  ; next word of the frame: same code
        waitd 4                         ; high 4
        clr   DOUT
        waitd 124                       ; low 124
        set   DOUT
        bra   bit

frame_end:
        waitd 4                         ; high 4
        clr   DOUT
        popnb r0                        ; next code already queued?
        bcc   i0
        popnb r1
        bcc   i1
        popnb r2
        bcc   i2
        call  pack
        waitd 124                       ; low 124, then the next frame at once
        set   DOUT
        bra   bit
i0:     waitd 124                       ; finish the sync low, then idle
        bra   newcode
i1:     waitd 124
        bra   n1
i2:     waitd 124
        bra   n2

; pack: r0 = b0:b1, r1 = b2:00, r6 = 4 words, then wordinit.
pack:
        swap  r0
        or    r0, r1
        mov   r1, r2
        swap  r1
        ldi   r6, 4
; wordinit: load the code into r4:r5, r2 = 12, first trit into r3.
wordinit:
        mov   r4, r0
        mov   r5, r1
        ldi   r2, 13                    ; nexttrit below makes it 12
; nexttrit: shift the next trit out of r4:r5 into r3, count it in r2
; (Z = 1 when r2 reaches 0, i.e. when called after the 12th trit).
nexttrit:
        ldi   r3, 0
        shl   r5
        rcl   r4
        rcl   r3
        shl   r5
        rcl   r4
        rcl   r3
        dec   r2
        ret
