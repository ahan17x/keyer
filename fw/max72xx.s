; max72xx.s: Keyer as the SPI master of one MAX7219 / MAX7221 LED driver.
;
; What it does. Thread 0 takes register writes from its inbox as byte
; pairs (address, then data) and sends each pair as one 16-bit frame,
; D15 first: address byte on D15-D8 as given, data byte on D7-D0
; (KT11.4, KT11.5). CLK idles low and the chip reads DIN on each CLK rise
; (KT11.1); DIN changes right after each CLK fall. LOAD falls before a
; frame and rises after its 16th CLK fall, which latches the frame
; (KT11.2, KT11.3). CLK never moves while LOAD is high, so the MAX7219 and
; the MAX7221 see the same thing (KT11.10). The chip's DOUT is not used
; (KT11.11); nothing goes to the outbox. Each LOAD low time carries
; exactly two bytes (KT11.12).
;
; Pins (outputs, all 0 at reset):
;   CLK  = uo5 (pin 21)
;   DIN  = uo6 (pin 22), the chip's serial input
;   LOAD = uo7 (pin 23), LOAD on the MAX7219, CS on the MAX7221
;
; Host interface: thread 0's inbox, byte pairs address, data; every pair
; becomes one frame, in order. Thread 1 is not used.
;
; Timing. Thread 0's timer ticks every HALF = CLK_HZ / 200000 cycles
; (5 us): every CLK high and low time in a frame is one tick (100 kHz
; CLK, inside KT11.6's 10 MHz limit). LOAD rises as the first instruction
; after reset, before CLK ever moves. In a frame: LOAD falls on a tick,
; CLK rises one tick later (KT11.7's 25 ns, with margin), DIN is written
; one slot after each CLK fall, a full tick before the next rise
; (KT11.8's 25 ns setup; hold 0 ns), LOAD rises one tick after the 16th
; CLK fall. The timer is restarted (SETT) after the pair has been popped,
; so LOAD stays high at least one tick (KT11.9's 50 ns) however long the
; host takes. A frame takes 35 ticks (175 us) plus about 10 slots when
; the next pair is already queued.
;
; Limits. CLK_HZ from 4 MHz (HALF 20 cycles, 10 slots per tick) up;
; HALF must fit 16 bits (CLK_HZ below 13.1 GHz). Tested at 60, 50 and
; 12 MHz. A pair whose data byte never arrives leaves LOAD high, waiting.
;
; TASK.md facts relied on: KT11.1, KT11.2, KT11.3, KT11.4, KT11.5, KT11.6,
; KT11.7, KT11.8, KT11.9, KT11.10, KT11.11, KT11.12.

        .equ  CLK_HZ, 60000000
        .equ  HALF, (CLK_HZ + 100000) / 200000   ; cycles per CLK half period (5 us)
        .assert HALF >= 20, "CLK_HZ below 4 MHz: too few slots per half period"
        .assert HALF <= 65535, "CLK_HZ too high for a 16-bit timer period"

        .equ  CLK, 21           ; uo5
        .equ  DIN, 22           ; uo6
        .equ  LOAD, 23          ; uo7

start:  set   LOAD              ; first: LOAD high before CLK ever moves
        ldw   r7, HALF          ; timer period: one CLK half period

frame:  pop   r1                ; address byte
        pop   r2                ; data byte
        swap  r1                ; address to D15-D8
        or    r1, r2            ; r1 = address << 8 | data
        ldi   r3, 16            ; bits per frame
        sett  r7                ; first tick HALF cycles from now: LOAD high >= HALF
        shl   r1                ; C = D15
        waitd 1
        clr   LOAD              ; LOAD falls, CLK low
        wrc   DIN               ; D15, a tick before the first rise

bit:    waitd 1
        set   CLK               ; the chip shifts DIN in
        shl   r1                ; C = next bit (0 after D0)
        waitd 1
        clr   CLK
        wrc   DIN               ; next bit while CLK is low
        djnz  r3, bit

        waitd 1
        set   LOAD              ; latch, one tick after the 16th fall
        jmp   frame
