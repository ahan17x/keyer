; adxl345.s: Keyer plays an ADXL345 accelerometer, a 4-wire SPI slave
; (TASK T2-52).
;
; What it does
;   SPI mode 3 slave (CPOL = 1, CPHA = 1, MSB first, 8-bit bytes, CS active
;   low; KT52.1/2, KT52.3). The first byte of each transaction is the
;   command: bit 7 R/W (1 = read), bit 6 MB, bits 5:0 the address (KT52.5).
;   Every following byte is a data byte until CS rises (KT52.5a); the
;   firmware does not count them or decode the address, the master decides
;   how many bytes it clocks. MOSI is sampled when the synchronised SCLK is
;   seen high (rising edge); MISO is changed only after SCLK is seen low
;   (falling edge), so it is stable from well before each rising edge until
;   the next falling edge. In a read, every data byte is popped from the
;   inbox at the falling edge that starts it and shifted out MSB first; in
;   a write and during every command byte MISO is not touched (it is 0:
;   cleared whenever CS is high; KT52.13, the master ignores it then).
;
; Pins
;   CS   = ui3 (pin 11), input     SCLK = ui4 (pin 12), input
;   MOSI = ui5 (pin 13), input     MISO = uo5 (pin 21), output, push-pull
;
; Host interface (thread 0 only)
;   Inbox:  the bytes the reads return, one per data byte of every read
;           transaction, in order (POP blocks if the inbox runs dry).
;   Outbox: every byte received on MOSI, in order: each command byte, each
;           write data byte and each filler byte of a read (PUSH blocks if
;           the outbox is full; a full outbox at a byte end loses time).
;
; Limits
;   No timer and no WAITD: every edge is found by pin waits on the
;   synchronised levels. The worst case from an SCLK fall on the pad to the
;   new MISO bit on the pad is LAT_CYC core cycles (the poll loop before the
;   first bit of a read byte, POP, SWAP, SHL, WRC, plus two fetch slots lost
;   to host-port use). The timing rule wants the last MISO change at least
;   20 ns before SCLK rises, so SCLK_MAX_HZ (1 MHz, the rate TASK.md uses;
;   250 kHz is slower) is checked against CLK_HZ by the .assert below; it
;   holds from 38 MHz up (measured worst in the simulator: 14 cycles).
;   The data sheet's 5 MHz (KT52.4) is not met: the pin synchroniser and
;   the slot rate alone exclude it.
;   After the 8th rise of a byte the firmware needs at most 9 slots (RDC,
;   RCL, DJNZ, PUSH, the R/W test, the CS/SCLK poll) before it polls for
;   the next fall; a fall during that time is still caught by the poll
;   (level, not edge), inside the latency above.
;   The first CS fall must come after CS has been seen high (the inputs
;   read 0 at reset).
;
; TASK.md facts relied on: KT52.1/2 (mode 3, MSB first, 8-bit), KT52.3 (CS
; active low, frames a transaction), KT52.4 (SCLK limit, not met: see
; above), KT52.5/5a (command byte, then data bytes until CS rises), KT52.10/11
; (MISO valid 20 ns before SCLK rises), KT52.13 (MISO ignored in a write).

        .equ CLK_HZ, 60000000

        .equ CS,   ui3
        .equ SCLK, ui4
        .equ MOSI, ui5
        .equ MISO, uo5

        .equ SCLK_MAX_HZ, 1000000
        .equ LAT_CYC, 18            ; worst SCLK fall -> MISO change, cycles
        .equ HALF_CYC, CLK_HZ / (2 * SCLK_MAX_HZ)
        .equ SETUP_CYC, (CLK_HZ * 20 + 999999999) / 1000000000   ; 20 ns, rounded up
        .assert HALF_CYC >= LAT_CYC + SETUP_CYC, "CLK_HZ too low for SCLK_MAX_HZ: MISO would change less than 20 ns before SCLK rises"

; r1 = byte being received, r2 = bit counter, r3 = scratch, r4 = byte being sent

start:
        clr   MISO
        wt1   CS                ; the judge drives CS high in cycle 1

idle:                           ; CS high (or about to be): MISO is free
        clr   MISO
        wt0   CS                ; transaction starts
        ldi   r2, 8
cmd_bit:                        ; command byte: MISO untouched
        wt0   SCLK              ; falling edge
        wt1   SCLK              ; rising edge: sample
        rdc   MOSI
        rcl   r1
        djnz  r2, cmd_bit
        push  r1
        mov   r3, r1
        andi  r3, 0x80          ; R/W bit
        bne   rd_wait

; ---- write: data bytes until CS rises
wr_wait:
        bp1   CS, idle
        bp1   SCLK, wr_wait     ; SCLK still high: keep polling
        ldi   r2, 8
        bra   wr_in
wr_bit:
        wt0   SCLK
wr_in:
        wt1   SCLK
        rdc   MOSI
        rcl   r1
        djnz  r2, wr_bit
        push  r1
        bra   wr_wait

; ---- read: data bytes until CS rises; one inbox byte per data byte
rd_wait:
        bp1   CS, idle
        bp1   SCLK, rd_wait     ; SCLK still high: keep polling
        pop   r4                ; SCLK fell: this byte is clocked, take its data
        swap  r4                ; data to bits 15:8
        shl   r4                ; C = bit 7
        wrc   MISO
        ldi   r2, 8
        bra   rd_in
rd_bit:
        wt0   SCLK              ; falling edge: next bit out
        shl   r4
        wrc   MISO
rd_in:
        wt1   SCLK              ; rising edge: sample MOSI
        rdc   MOSI
        rcl   r1
        djnz  r2, rd_bit
        push  r1
        bra   rd_wait
