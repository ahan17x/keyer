; ir_nec.s: NEC infrared remote control transmitter (Keyer firmware, thread 0).
;
; What it does: drives an IR LED with 38 kHz carrier bursts carrying NEC
; frames and repeat codes. For each host message it sends one frame
; (9 ms leader burst, 4.5 ms space, address low, address high, command,
; ~command, LSB first, pulse distance coded, then the stop burst) and then
; `repeats` repeat codes (9 ms burst, 2.25 ms space, one 562.5 us burst).
; Transmissions start 108 ms apart (start to start) while messages are
; waiting; a message that arrives later is sent as soon as it arrives.
;
; Pins: uo5 (pin 21) LED drive, 1 = LED on, low whenever no carrier pulse is
; on. No other pin is used.
;
; Host interface: thread 0 inbox, 4-byte messages
;   address_low, address_high, command, repeats (0..255).
; The address bytes are sent as given (standard or extended NEC, K11.11);
; the firmware computes ~command. The outbox is not used.
;
; Timing: one timer tick = TPER cycles, about 1/(3 x 38 kHz). A carrier period
; is 3 ticks: 1 tick high, 2 ticks low (duty 1/3, K11.2). Every burst start
; and every pin edge is on the tick grid (WAITD), so pulse distances are
; whole ticks rounded from the protocol's values at the actual tick length.
; Carrier at 60 MHz: 1578 cycles (38.02 kHz); 50 MHz: 1317 (37.97 kHz);
; 1 MHz: 27 cycles (37.04 kHz, -2.5 %). Bursts: 21 carrier periods
; (K11.3, K11.10), leaders 342 periods at 60/50 MHz, 333 at 1 MHz.
;
; Limits: CLK_HZ from 1 MHz (TPER >= 9: the burst loop needs 3 slots
; between ticks) to about 7 GHz (16-bit tick counts). The 108 ms spacing
; is measured from the previous leader start; the next leader starts one
; tick plus a few slots after the 108 ms mark (under 0.05 %). A message
; whose bytes arrive one at a time is started after its fourth byte.
;
; Facts relied on (TASK.md): K11.1 pulse distance coding, K11.2 38 kHz,
; duty 1/3, K11.3 562.5 us bursts, K11.4 bit distances 1.125/2.25 ms LSB
; first, K11.5 frame layout, K11.6 stop burst, K11.7 repeat code, K11.8
; 108 ms, K11.9 +-5 % carrier, K11.10 >= 10 periods a burst, K11.11 address
; bytes as given, K11.12 decoder tolerance, K11.13 no low gap of 26 us inside
; a burst and bursts end low, K11.14 the decoder forgets after 20 ms.

        .equ CLK_HZ, 60000000
        .equ LED, uo5                                   ; pin 21

        .equ TPER, (CLK_HZ + 57000) / 114000            ; cycles a tick (carrier / 3)
        .equ CPER, 3 * TPER                             ; cycles a carrier period
        ; burst lengths in carrier periods, rounded
        .equ NLEAD, (9000 * CLK_HZ + 500000 * CPER) / (1000000 * CPER)
        .equ NBIT, (5625 * CLK_HZ + 5000000 * CPER) / (10000000 * CPER)
        ; pulse distances in ticks, rounded
        .equ D0, (1125 * CLK_HZ + 500000 * TPER) / (1000000 * TPER)
        .equ D1, (2250 * CLK_HZ + 500000 * TPER) / (1000000 * TPER)
        .equ DLEAD, (13500 * CLK_HZ + 500000 * TPER) / (1000000 * TPER)
        .equ DREP, (11250 * CLK_HZ + 500000 * TPER) / (1000000 * TPER)
        .equ D108, (108000 * CLK_HZ + 500000 * TPER) / (1000000 * TPER)
        ; space ticks after a burst (a burst takes 3 ticks a period)
        .equ LSPACE, DLEAD - 3 * NLEAD
        .equ RSPACE, DREP - 3 * NLEAD
        .equ W0, D0 - 3 * NBIT
        .equ W1, D1 - 3 * NBIT

        .assert TPER >= 9, "CLK_HZ too low: the burst loop needs 9 cycles a tick"
        .assert D108 < 65536, "CLK_HZ too high for 16-bit tick counts"
        .assert NBIT >= 10, "burst shorter than 10 carrier periods"
        .assert CPER * 1000 >= CLK_HZ * 1000 / 39900, "carrier above 38 kHz + 5 %"
        .assert CPER * 1000 <= CLK_HZ * 1000 / 36100, "carrier below 38 kHz - 5 %"

start:  clr   LED
next:   pop   r5                ; address low
        pop   r0                ; address high
        swap  r0
        or    r5, r0            ; r5 = address high:low
        pop   r6                ; command
        mov   r0, r6
        xori  r0, 0xFF
        swap  r0
        or    r6, r0            ; r6 = ~command:command
        pop   r3                ; repeats
        call  lead              ; SETT, 9 ms leader burst
        ldw   r2, LSPACE
        ldi   r4, 32
bitl:   ldi   r1, NBIT
        call  sb                ; space r2 ticks, then the bit's burst
        ldw   r2, W0
        shr   r6                ; C = next bit, LSB first (r6:r5 >> 1)
        rcr   r5
        bcc   bit0
        ldw   r2, W1
bit0:   djnz  r4, bitl
        ldi   r1, NBIT
        call  sb                ; the stop burst after the last bit's space
reps:   call  tail              ; to the 108 ms mark
        cmpi  r3, 0
        beq   next
        dec   r3
        call  lead              ; repeat code: 9 ms burst,
        ldw   r2, RSPACE        ; 2.25 ms space,
        ldi   r1, NBIT
        call  sb                ; one burst
        bra   reps

; tail: wait out the r7 ticks left to the 108 ms mark
tail:
tw:     waitd 1                 ; timing: late only below about 3 MHz; the loop catches up in a few ticks
        djnz  r7, tw            ; bound 1
        ret

; sb: wait r2 (>= 1) ticks, then a burst of r1 (>= 1) carrier periods;
; returns at the end of the last period (line low). r7 -= r2 + 3 r1.
sb:     sub   r7, r2
        sub   r7, r1
        sub   r7, r1
        sub   r7, r1
        bra   sw

; lead: start a transmission: restart the timer (108 ms account in r7) and
; send the 9 ms leader burst one tick later.
lead:   ldw   r7, D108 - 2 - 3 * NLEAD
        ldi   r2, 1
        ldw   r1, NLEAD
        ldw   r0, TPER
        sett  r0
sw:     waitd 1                 ; timing: the first ticks of a space may be late below about 5 MHz; the loop catches up long before the burst
        djnz  r2, sw            ; bound 1
bl:     set   LED               ; one slot after the tick, as every SET
        waitd 1
        nop                     ; CLR also one slot after its tick
        clr   LED
        waitd 2
        djnz  r1, bl            ; bound 1
        ret
