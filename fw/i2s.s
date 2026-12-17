; i2s.s: Keyer as the master transmitter of a Philips I2S bus (task 24).
;
; What it does. Generates SCK and WS and sends 16-bit stereo frames on SD,
; MSB first, left word with WS = 0, right word with WS = 1 (K24.3, K24.4).
; WS changes together with each word's LSB, one clock before the next MSB
; (K24.5). SD and WS change just after SCK's rising edge, where the receiver
; has already latched them (K24.6, K24.8). The first rising edge of SCK is a
; leading clock with WS = 0 and SD = 0; the first frame's left MSB follows on
; the next rising edge. The clock never stops (K24.2): at every frame start
; the inbox is checked, and when it is empty the frame is silence (both
; words 0). A frame is never split.
;
; Pins (push-pull outputs, 0 at reset): SCK = uo5 (pin 21), WS = uo6
; (pin 22), SD = uo7 (pin 23). Nothing is read.
;
; Host interface. Thread 0's inbox: frames of four bytes, left high, left
; low, right high, right low (two 16-bit two's-complement words). The
; outbox is not used. The host starts thread 0 only; thread 0 starts
; thread 1 (which also begins at PC 0 and branches on its thread id).
;
; Threads. Thread 1 is the clock: its timer ticks every half period
; (HALF = CLK_HZ / SCK_HZ / 2 cycles) and it toggles SCK on each tick, so
; HIGH = LOW = T/2 (K24.7) and every period is exactly 2 * HALF cycles
; (K24.9: 24 cycles at 60 MHz, 20 at 50 MHz, 400 at 50 MHz / 125 kHz).
; Thread 0 is the data: it waits for each rising edge of SCK (WTR) and
; writes the next SD bit (and WS) about T/4 after it (5 to 7 cycles at 60
; and 50 MHz, about 100 at 125 kHz), inside the window of 1 cycle to 0.8 T
; after the rising edge (K24.8, K24.11).
;
; Limits. CLK_HZ / SCK_HZ must be an even number of cycles, from 20 to
; about 2060 (thread 0 needs DLY + 10 slots between two rising edges at a
; frame boundary; DELAY takes at most 255); the .assert lines enforce this.
; After a frame's first byte, the other three must arrive before they are needed: the second within 7 SCK periods,
; the third within 15, the fourth within 23 (the judge's 64-cycle byte
; spacing meets this at every rate named). A byte that is late stalls the
; data thread (POP blocks) and corrupts the stream; the clock keeps running.
;
; Facts relied on (TASK.md): K24.1 (master drives SCK and WS), K24.2
; (continuous clock), K24.3 (16-bit two's complement, MSB first), K24.4
; (WS 0 = left, 1 = right), K24.5 (WS one clock before the MSB), K24.6
; (receiver latches on SCK rising), K24.7 (HIGH, LOW >= 0.35 T), K24.8
; (changes after the rising edge, within 0.8 T), K24.9 (2.5 MHz +-10 %),
; K24.10 (timing relative to T), K24.11 (0.2 T set-up), K24.14 to K24.16
; (sigrok i2s decoder: leading WS = 0 clock starts it).

        .equ CLK_HZ, 60000000
        .equ SCK_HZ, 2500000
        .equ HALF, CLK_HZ / SCK_HZ / 2          ; timer ticks per SCK half period

        ; Thread 0 changes SD and WS about T/4 after each rising edge: 3
        ; cycles of edge-detect latency plus DELAY DLY (2 * (DLY + 1) cycles).
        ; At the bench rate that is 2 us after the edge, two samples of a
        ; 1 MS/s analyser, so the change is never seen together with the edge.
        .equ DLY, (CLK_HZ / SCK_HZ / 4 - 3) / 2 - 1

        .assert CLK_HZ / SCK_HZ == 2 * HALF, "CLK_HZ / SCK_HZ must be even"
        .assert HALF >= 10, "SCK period must be at least 20 cycles"
        .assert HALF < 65536, "SCK half period does not fit the timer"
        .assert DLY >= 0, "SCK period too short for the data delay"
        .assert DLY <= 255, "SCK period too long for DELAY (T at most about 2060 cycles)"
        .assert DLY + 9 <= HALF, "thread 0 cannot keep up: SCK period too short"

        .equ SCK, uo5
        .equ WS,  uo6
        .equ SD,  uo7

; ---------------------------------------------------------------- entry
; Both threads start at PC 0; bit 6 of the status word is the thread id.
entry:
        rds   r7
        andi  r7, 0x40
        bne   clock                 ; thread 1: the clock
        start                       ; thread 0: start thread 1, then data

; ---------------------------------------------------------------- thread 0
; Frame start. The edge before the left MSB has not been seen yet; the
; inbox decides data or silence for the whole frame.
frame:
        bfe   silence
data:
        pop   r0                    ; left high
        swap  r0
        ldi   r1, 8
lh:     shl   r0                    ; C = next bit
        wtr   SCK                   ; rising edge: previous bit latched
        delay DLY
        wrc   SD
        djnz  r1, lh
        pop   r0                    ; left low
        swap  r0
        ldi   r1, 7
ll:     shl   r0
        wtr   SCK
        delay DLY
        wrc   SD
        djnz  r1, ll
        shl   r0                    ; left LSB, WS -> right
        wtr   SCK
        delay DLY
        wrc   SD
        set   WS
        pop   r0                    ; right high
        swap  r0
        ldi   r1, 8
rh:     shl   r0
        wtr   SCK
        delay DLY
        wrc   SD
        djnz  r1, rh
        pop   r0                    ; right low
        swap  r0
        ldi   r1, 7
rl:     shl   r0
        wtr   SCK
        delay DLY
        wrc   SD
        djnz  r1, rl
        shl   r0                    ; right LSB, WS -> left
        wtr   SCK
        delay DLY
        wrc   SD
        clr   WS
        bfne  data                  ; next frame: data if a byte is waiting
        ; fall through: silence

; A silence frame: SD = 0 for 32 bits, WS as for a data frame.
silence:
        ldi   r1, 15
        wtr   SCK                   ; edge before the left MSB
        delay DLY
        clr   SD                    ; left MSB = 0
sl:     wtr   SCK                   ; 15 edges: left bits 14..0 latched ...
        djnz  r1, sl
        delay DLY
        set   WS                    ; ... with the left LSB, WS -> right
        ldi   r1, 16
sr:     wtr   SCK                   ; 16 edges: right bits 15..0 (all 0)
        djnz  r1, sr
        delay DLY
        clr   WS                    ; with the right LSB, WS -> left
        bfne  data
        bra   silence

; ---------------------------------------------------------------- thread 1
; SCK: low until the first tick (the leading clock), then a square wave
; with one edge per timer tick.
clock:
        ldw   r0, HALF
        sett  r0
ck:     waitd 1
        set   SCK                   ; rising edge
        waitd 1
        clr   SCK                   ; falling edge
        bra   ck
