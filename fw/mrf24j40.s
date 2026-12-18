; mrf24j40.s: Keyer thread 0 as the SPI host of a Microchip MRF24J40 radio.
;
; What it does: takes register operations from the host (thread 0's inbox)
; and runs each as one SPI transaction to the radio, mode 0,0, MSB first
; (KT5.1, KT5.2, KT5.4). Short accesses are 16 bits, `0 A5..A0 W` then the
; data byte (KT5.6, KT5.7); long accesses are 24 bits, `1 A9..A0 W`, four
; 0 bits, then the data byte (KT5.8, KT5.9). A read sends 0x00 in the data
; byte and returns the byte the radio puts on SDO in it to the outbox.
; Every don't-care bit is sent as 0. Thread 1 is not used.
;
; Pins:
;   CS   uio4 (pin 4)   push-pull output, active low (KT5.3); driven high
;                       before it is enabled, so reset (pull-up) to the
;                       first transaction shows no CS edge.
;   SCK  uo5 (pin 21)   idles low (KT5.2).
;   SDI  uo6 (pin 22)   the radio's data in (our MOSI); 0 between transactions.
;   SDO  ui3 (pin 11)   the radio's data out (our MISO), read on the slot that
;                       raises SCK, i.e. the level just before the rising edge.
;
; Host interface (thread 0's inbox -> SPI -> outbox):
;   00 a          short read  (a = 0..0x3F)        -> outbox: data byte
;   01 a d        short write                      -> nothing
;   02 lo hi      long read   (lo + 256 hi, 0..0x38F) -> outbox: data byte
;   03 lo hi d    long write                       -> nothing
;   No other op byte is handled (none is sent).
;
; Timing: the thread's timer ticks every HALF = ceil(CLK_HZ / 500000) core
; cycles (2 us, SCK 250 kHz); every edge below is written in the slot right
; after a WAITD, so it lands on the tick grid with a constant offset.
;   CS fall -> first SCK rise   2 ticks (4 us; KT5.12 param 70 is 50 ns)
;   SCK high, SCK low           1 tick each (2 us; params 71, 72: 50 ns)
;   SDI changes 3 slots (6 cycles) after each SCK fall: SCK is low, 2 us less
;     6 cycles before the next rise, and 2 us after the last rise (param 74)
;   last SCK fall -> CS rise    1 tick (2 us; param 83: 50 ns)
;   CS low                      (2 bits + 2) ticks = bits x 4 us + 4 us
;   CS high                     1 tick plus the slots that pop and build the
;     next operation (about 2.5 us at 60 MHz), when the inbox holds it
;   SDO (KT5.5, KT5.12 param 80): the radio changes it 50 ns after a fall;
;     it is read 2 us after that.
;   First CS fall: about 4 to 5 us after reset when the host sends a byte
;   every 64 cycles (the bytes of the first operation must arrive).
;
; Limits: one operation per transaction, no burst (sequential) access; the
; op byte is trusted (bit 1 = long, bit 0 = write). The CS-high time grows
; by however long the next operation's bytes take to arrive. Runs at
; CLK_HZ >= 12 MHz (the .assert); checked at 60 and 50 MHz.
;
; Facts relied on (TASK.md): KT5.1 to KT5.9 (mode, CS, frame formats),
; KT5.12 params 70, 71, 72, 74, 80, 83 (SPI timing), and the judge's rules J
; (2 us phases, 2 us CS setup, 2 to 10 us CS high, CS low bound, first CS
; fall within 50 us).

        .equ CLK_HZ, 60000000
        .equ HALF, (CLK_HZ + 499999) / 500000   ; cycles per SCK phase (2 us)
        .assert HALF >= 24, "CLK_HZ below 12 MHz: CS high could pass 10 us"
        .assert HALF <= 65535, "CLK_HZ too high for the 16-bit timer period"

        .equ CS,  uio4
        .equ SCK, uo5
        .equ SDI, uo6
        .equ SDO, ui3

        ; r0 op, r1:r2 frame left-aligned at bit 31 of r1, r3 bits read,
        ; r4 bit count, r5 scratch, r7 HALF

start:  set   CS                ; CS high before it is driven
        oen   CS
        ldw   r7, HALF

main:   pop   r0                ; op
        pop   r1                ; a (short) or lo (long)
        ldi   r2, 0
        cmpi  r0, 2
        bcc   long
        ; short: r1 = (a << 1 | W) << 8 | d
        ldi   r4, 16
        shl   r1
        cmpi  r0, 1
        bne   s_rd
        ori   r1, 1             ; W
        swap  r1
        pop   r5                ; d
        or    r1, r5
        bra   go
s_rd:   swap  r1                ; data byte 0x00
        bra   go
        ; long: r1 = 0x8000 | a << 5 | W << 4, r2 = d << 8
long:   ldi   r4, 24
        pop   r5                ; hi
        ori   r5, 4             ; (0x400 | a) << 5 = 0x8000 | a << 5
        swap  r5
        or    r1, r5
        shl   r1
        shl   r1
        shl   r1
        shl   r1
        shl   r1
        cmpi  r0, 3
        bne   go                ; read: data byte 0x00
        ori   r1, 0x10          ; W
        pop   r2                ; d
        swap  r2

go:     sett  r7                ; restart the tick grid
        ldi   r3, 0
        waitd 1
        clr   CS                ; CS fall on a tick
        shl   r2
        rcl   r1
        wrc   SDI               ; first bit (MSB)
        waitd 1
bit:    waitd 1
        set   SCK               ; rise: the radio samples SDI
        rdc   SDO               ; SDO as it was just before the rise
        rcl   r3
        waitd 1
        clr   SCK               ; fall: the radio changes SDO
        shl   r2
        rcl   r1
        wrc   SDI               ; next bit (0 after the last)
        djnz  r4, bit
        waitd 1
        set   CS                ; CS rise 1 tick after the last fall
        mov   r5, r0
        andi  r5, 1
        bne   main              ; write: nothing to return
        push  r3                ; read: the last 8 bits on SDO
        bra   main
