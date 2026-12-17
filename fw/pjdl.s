; pjdl.s: PJDL v4.1 mode 1 frame transmitter (PJON's single-wire link), Task 12.
;
; What it does. Thread 0 takes frames from its inbox and sends each on one
; wire as a PJDL mode 1 frame: the frame initializer (3 sync pads) and then
; the frame's bytes back to back, each a sync pad (116 us high, 44 us low)
; and 8 data bits of 44 us, least significant first, high = 1 (K12.1-K12.3).
; Before every frame the line is driven low for 750 us (>= 512 us, K12.4;
; TASK timing 1 asks 600..900). If the host asks for a response, the line
; stays low 33 us after the last data bit, then keep-busy pulses follow
; (K12.5, K12.6): high 11 us, one every 44 us rise to rise; between pulses
; (33 us) the line is released and polled every us. A high level while
; listening is the recipient's answer (K12.7): pulses stop, the line stays
; released, the firmware syncs on the falling edge of the second sync pad,
; reads the 8 bits at their centres and drives the line low again 397 us
; after that edge (1 us after the nominal end of the 672 us answer). With
; no answer it sends 34 pulses (the last ends 1496 us after the last data
; bit, TASK timing 4) and drives low.
;
; Pin. uio4, push-pull. Driven low from reset (OEN, uio_out is 0 at reset)
; and kept driven, except between keep-busy pulses and during an answer,
; when it is released (OEF); the line's pull-down holds it low (K12.8).
;
; Host interface (thread 0 only; thread 1 unused).
;   inbox:  H, then n = H & 0x7F frame bytes (1..127); H & 0x80 asks for
;           a response.
;   outbox, per frame: 0x00 frame sent, no response asked;
;           0x01 R response asked and byte R received;
;           0x02 response asked, none started before the timeout.
;   n = 0 sends nothing and answers 0x00.
;
; Timing. The thread timer ticks every microsecond (P = CLK_HZ / 1e6
; cycles); every edge Keyer makes is the instruction right after a WAITD,
; so all of a frame's edges sit on the 1 us grid started by its first
; rising edge (TASK timing 2). Response bits are sampled on a grid restarted
; (SETT) at the falling edge of the answer's second sync pad.
;
; Limits. CLK_HZ must be a whole number of MHz, 4 to 255 MHz (asserted).
; The frame's bytes must already be in the inbox when the frame starts (the
; next byte is popped during the previous byte's last bit; a late byte
; stretches that bit). At clocks below 6 MHz the listening poll is every
; 3 us instead of 1 us. The listening relies on the pull-down: on a line
; with a pull-up, a released line reads high and is taken as an answer.
; An answer whose second pad does not fall within ~120 us of where it is
; expected is abandoned: the firmware waits for the line to be low, drives
; it low and reports 0x02.
;
; Facts relied on: K12.1, K12.2, K12.3, K12.4, K12.5, K12.6, K12.7, K12.8,
; K12.9 (timeout chosen by TASK: 34 pulses), K12.11 (pad 116, no preamble).

.equ CLK_HZ, 60000000
.equ P, CLK_HZ / 1000000            ; timer period: cycles per microsecond
.assert P * 1000000 == CLK_HZ, "CLK_HZ must be a whole number of MHz"
.assert (P >= 4) & (P <= 255), "CLK_HZ must be 4 to 255 MHz"

.equ LINE, 4                        ; uio4
.equ PAD_US, 116                    ; K12.1 padding bit
.equ BIT_US, 44                     ; K12.1 data bit
.equ IDLE_US, 250                   ; idle low = 3 * IDLE_US = 750 us
.equ GAP_US, 33                     ; low after the last data bit / listening time
.equ SHORT_US, 11                   ; keep-busy pulse (K12.6)
.equ NPULSE, 34                     ; TASK timing 4
.equ POLL, 3 - 2 * (P >= 6)         ; listening poll step in us (1, or 3 at slow clocks)
.equ NLISTEN, GAP_US / POLL         ; polls per listening window
.equ SEEK_US, 200                   ; answer rise to inside its second pad's high
.equ SEEK_TO, 120                   ; give up on the second pad's fall after this
.equ HALF_US, BIT_US / 2            ; F2 + 44 + 22: centre of bit 0
.equ RESP_END, 396               ; F2 to the end of the answer: 44 + 8 * 44 (K12.2)
.equ END_US, RESP_END + 1 - HALF_US - 8 * BIT_US   ; last sample (F2 + 374) to drive (F2 + 397)
.assert END_US == 23, "end of answer"

start:
        oen     LINE                ; drive the line low from the start
        ldi     r7, P
main:
        pop     r1                  ; header H
        mov     r3, r1
        andi    r3, 0x7F            ; n
        beq     sent
        pop     r2                  ; first byte
        sett    r7                  ; 1 us ticks; idle counted from here
        waitd   IDLE_US
        waitd   IDLE_US
        waitd   IDLE_US
        set     LINE                ; first rising edge of the frame
        ldi     r4, 3
init:                               ; frame initializer: 3 sync pads
        waitd   PAD_US
        clr     LINE
        waitd   BIT_US
        set     LINE                ; next pad (the 3rd is the first byte's)
        djnz    r4, init
byte:                               ; this byte's pad is high
        ldi     r4, 8
        waitd   PAD_US
        clr     LINE                ; sync data bit, low
        shr     r2                  ; C = bit 0
bits:
        waitd   BIT_US
        wrc     LINE                ; data bit
        shr     r2                  ; C = next bit
        djnz    r4, bits
        dec     r3
        beq     last
        pop     r2                  ; next byte (already waiting, TASK)
        setc                        ; next: a pad, high
        bra     tail
last:
        clc                         ; end of frame: low
tail:
        waitd   BIT_US              ; timing: the host has the frame's bytes waiting (TASK idle rule); a late byte only stretches this bit
        wrc     LINE
        bcs     byte
        ; frame sent; the last data bit ended on this edge (E)
        cmpi    r1, 0x80
        bcs     sent                ; H < 0x80: no response asked
        ldi     r4, NPULSE
        waitd   GAP_US              ; low 33 us after the last data bit
        set     LINE                ; first keep-busy pulse
high:
        ldi     r5, NLISTEN - 1     ; polls in the coming listening window
        waitd   SHORT_US
        clr     LINE                ; pulse falls, driven low
        djnz    r4, listen
        ldi     r0, 2               ; 34 pulses and no answer: stay low
        bra     report
listen:
        oef     LINE                ; release: the pull-down holds it low
        set     LINE                ; output 1 for the next pulse (released now)
poll:
        bp1     LINE, got
        waitd   POLL
        djnz    r5, poll
        bp1     LINE, got
        waitd   POLL
        oen     LINE                ; next pulse rises, 44 us after the last
        bra     high

got:                                ; the recipient's answer rose (Rr) up to POLL us ago
        waitd   SEEK_US             ; inside the second pad's high (Rr+160..Rr+276)
        setd    SEEK_TO
        wtft    LINE                ; falling edge of the second pad (F2)
        bcs     bad
        sett    r7                  ; restart the grid at F2
        ldi     r4, 8
        waitd   HALF_US
rbit:
        waitd   BIT_US              ; centre of bit i: F2 + 66 + 44 i
        rdc     LINE
        rcr     r0
        djnz    r4, rbit
        clr     LINE                ; output 0 (still released)
        waitd   END_US
        oen     LINE                ; answer over (F2 + 396): drive low again
        swap    r0
        andi    r0, 0xFF
        ldi     r6, 1
        push    r6
        bra     report

bad:                                ; no proper answer: wait until the line is low
        clr     LINE
        wt0     LINE
        oen     LINE
        ldi     r0, 2
        bra     report

sent:
        ldi     r0, 0
report:
        push    r0
        jmp     main
