; adf435x.s -- Keyer as the SPI master that writes the registers of an
; ADF4350/ADF4351 wideband synthesizer (T2-16). Thread 0 only.
;
; What it does
;   For every 4 bytes in thread 0's inbox (most significant byte first:
;   byte 0 = DB31..DB24, byte 3 = DB7..DB0) it shifts the 32 bits out on
;   DATA, DB31 first, one bit per CLK period (SPI mode 0: CLK idles low,
;   the chip samples DATA on the rising CLK edge), then pulses LE high once
;   to latch the word into the register its control bits C3..C1 (DB2..DB0)
;   select. Words go out in the order received, as they are: the firmware
;   does not check or change them. The bus has no read-back.
;
; Pins
;   CLK  uo5 (pin index 21, package pin 21)
;   DATA uo6 (pin index 22, package pin 22)
;   LE   uo7 (pin index 23, package pin 23)
;   All three are 0 from reset (the idle state) and are only cleared at
;   start, so neither LE nor CLK rises before the first word.
;
; Host interface
;   Inbox 0: register words, 4 bytes each, MSB first. The outbox is not
;   used. Between words the thread blocks in POP with CLK and LE low.
;
; Timing (timer of thread 0, one tick = HALF cycles = ceil(CLK_HZ/400000),
; 2.5 us: 150 cycles at 60 MHz, 125 at 50 MHz; CLK is 200 kHz)
;   Each bit: DATA is written 2 slots after the CLK fall (or after SETT
;   for the first bit); CLK rises on the next tick and falls on the tick
;   after. So CLK high and low are one tick each (>= 2 us), and every DATA
;   edge is about one tick (>= 2.3 us) from any rising CLK edge.
;   After the 32nd fall: one tick of CLK low, LE high for one tick, then
;   LE low; the next word's first rise is at least one tick after SETT,
;   which comes after the LE fall. 32 rising edges per LE pulse, none
;   after the last. One word takes 66 ticks plus a few slots, about
;   165 us (budget 200 us per word).
;   The loops are 5 slots or fewer between deadlines, so the timing holds
;   down to HALF = 10 (4 MHz).
;
; Limits
;   No read-back, no checking of the words. CLK_HZ must give 8 <= HALF
;   <= 65535 (CLK_HZ from 2.8 MHz to 26 GHz; see the .assert lines).
;
; Facts relied on (TASK.md): KT16.1 (SPI mode 0, MSB first, rising-edge
; sampling), KT16.2 (32-bit word, control bits DB2..DB0 select R0..R5),
; KT16.3 (LE rise latches the shift register), KT16.4 (register map
; R0..R5), KT16.5 (LE low while shifting, one pulse per word), KT16.6
; (ns minimums t1..t7, no maximum; met with microseconds here),
; KT16.7 (no read-back), KT16.11 and KT16.12 (the host's word order; the
; firmware keeps it), KT16.15 and KT16.16 (decoder: LE low from reset is an
; open transfer; a stray CLK rise is a data bit).

        .equ CLK_HZ, 60000000
        .equ HALF, (CLK_HZ + 399999) / 400000   ; half CLK period in cycles
        .assert HALF >= 8, "HALF too small: the bit loop needs 4 slots per half period"
        .assert HALF <= 65535, "HALF does not fit the 16-bit timer period"

        .equ CLK, 21            ; uo5
        .equ DAT, 22            ; uo6
        .equ LE,  23            ; uo7

start:  clr     CLK
        clr     DAT
        clr     LE
        ldw     r7, HALF

word:   pop     r1              ; byte 0: DB31..DB24
        swap    r1
        pop     r3              ; byte 1: DB23..DB16
        or      r1, r3          ; r1 = DB31..DB16
        pop     r2              ; byte 2: DB15..DB8
        swap    r2
        pop     r3              ; byte 3: DB7..DB0
        or      r2, r3          ; r2 = DB15..DB0
        ldi     r4, 32          ; bits per word
        sett    r7              ; tick grid starts here
        shl     r2
        rcl     r1              ; C = DB31

bit:    wrc     DAT             ; DATA = this bit (CLK is low)
        waitd   1
        set     CLK             ; rising edge: the chip samples DATA
        shl     r2
        rcl     r1              ; C = next bit
        waitd   1
        clr     CLK             ; falling edge
        djnz    r4, bit

        waitd   1               ; CLK low one tick before LE rises
        set     LE              ; latch the word
        waitd   1
        clr     LE
        jmp     word            ; next word; SETT gives >= 1 tick before the next rise
