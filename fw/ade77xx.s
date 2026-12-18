; ade77xx.s: Keyer plays an Analog Devices ADE7758 energy-metering IC, the
; SPI slave, to the meter's microcontroller (the SPI master). Task T2-2.
;
; What it does
;   SPI mode 1 (CPOL 0, CPHA 1), MSB first (KT2.1, KT2.2, KT2.3). Each
;   CS-low window is one access (KT2.11). The command byte is sampled on 8
;   falling SCLK edges (bit 7 = 1 write, 0 read; bits 6:0 = register,
;   KT2.8). The register's width in bytes comes from the table of KT2.9.
;   - Read: each data byte comes from thread 0's inbox (one inbox byte per
;     data byte), except a read of CHKSUM (0x7E), which sends the checksum.
;     Each bit goes on DOUT right after the SCLK rising edge that starts it
;     (KT2.3) and is held until the next rising edge; after the last bit it
;     is held until CS rises, then DOUT returns to 0.
;   - Write: the data bytes are sampled on DIN at falling edges.
;   - CHKSUM (KT2.10): the number of 1 bits shifted out on DOUT in the
;     previous read; a read of CHKSUM sets it to the count of its own bits;
;     writes do not change it. 0 before the first read.
;   - CS rising during the command byte aborts the access (KT2.11): the
;     partial byte is dropped and nothing is pushed.
;   - DOUT stands for high impedance (KT2.12) by 0: it is 0 at reset, at
;     every CS fall, through command bytes, the t9 gap and writes, and after
;     CS rises.
;
; Pins (assembler index): SCLK in ui3 (11), DIN in ui4 (12), CS in ui5
;   (13), DOUT out uo5 (21). No other pin is touched.
;
; Host interface (thread 0)
;   Inbox:  the read answers, one byte per read data byte, in order (none
;           for a CHKSUM read).
;   Outbox: per complete access the command byte, then for a write the data
;           bytes in the order received. Nothing for an aborted command.
;
; Limits
;   - A slave: no timer is used, so nothing depends on CLK_HZ beyond the
;     edge-reaction time. From the SCLK rising edge to the bit on DOUT is
;     at most about 8 core cycles (2 synchroniser + slot alignment + 2
;     slots): 133 ns at 60 MHz, 160 ns at 50 MHz, 333 ns at 24 MHz, within
;     the 500 ns of the DOUT rules. Each SCLK half period must be at least
;     about 16 core cycles (the command-bit polling loop plus the work after
;     a bit), and the t9 gap after a read command at least about 30 slots
;     (60 cycles: 1 us at 60 MHz, 2.5 us at 24 MHz).
;   - The master may abort only during the command byte (as TASK.md says
;     it does); after the command byte the access runs the register's full
;     width and then waits for CS to rise.
;   - An access starts only on a CS fall seen after CS was high (at reset
;     CS reads low until the master raises it).
;   - Registers outside KT2.9's table are treated as 1 byte wide (0x00 as
;     2 bytes).
;   - The inbox must hold the next read byte by the rising edge that starts
;     it (POP blocks); the outbox is pushed with a blocking PUSH.
;
; Facts relied on: KT2.1, KT2.2, KT2.3, KT2.8, KT2.9, KT2.10, KT2.11,
;   KT2.12; master timing KT2.4 to KT2.7 as TASK.md's judge keeps it
;   (500 kHz SCLK, t9 = 4 us); KT2.13 for the DOUT validity time.
;
; Registers: r0 = 0, r1 = command shift register, r2 = bit count,
;   r3 = bytes left, r4 = data shift register, r5 = ones sent in this read,
;   r6 = checksum, r7 = register address.

        .equ CLK_HZ, 60000000
        .equ SCLK, 11           ; ui3
        .equ DIN,  12           ; ui4
        .equ CS,   13           ; ui5
        .equ DOUT, 21           ; uo5

start:  clr   DOUT
        ldi   r0, 0
        ldi   r6, 0             ; checksum before any read

idle:   wt1   CS                ; CS high: no access (also the reset state)
        clr   DOUT              ; high impedance between accesses
        wt0   CS                ; CS fall: a new access, interface reset

; ---- command byte: 8 bits on falling edges, abort if CS rises
        ldi   r2, 8
cbit:
chi:    bp1   CS, idle          ; aborted: drop the partial byte
        bp0   SCLK, chi         ; wait for SCLK high
clo:    bp1   CS, idle
        bp1   SCLK, clo         ; wait for SCLK low (the falling edge)
        rdc   DIN
        rcl   r1
        djnz  r2, cbit
        andi  r1, 0xFF
        mov   r7, r1
        andi  r7, 0x7F          ; register address

; ---- width in bytes (KT2.9) into r3
        cmpi  r7, 0x1B
        bhs   wid_h
        cmpi  r7, 0x12
        bhs   wid_m
        cmpi  r7, 0x0A          ; 0x00-0x09: 2
        blo   wid2
        cmpi  r7, 0x10          ; 0x0A-0x0F: 3
        blo   wid3
        cmpi  r7, 0x11          ; 0x10: 2
        blo   wid2
        bra   wid1              ; 0x11: 1
wid_m:  cmpi  r7, 0x13          ; 0x12: 3
        blo   wid3
        cmpi  r7, 0x18          ; 0x13-0x17: 1
        blo   wid1
        bra   wid3              ; 0x18-0x1A: 3
wid_h:  cmpi  r7, 0x24
        bhs   wid_t
        cmpi  r7, 0x1D          ; 0x1B-0x1C: 2
        blo   wid2
        bra   wid1              ; 0x1D-0x23: 1
wid_t:  cmpi  r7, 0x3F          ; 0x24-0x3E: 2
        blo   wid2
        cmpi  r7, 0x45          ; 0x3F-0x44: 1
        blo   wid1
        cmpi  r7, 0x49          ; 0x45-0x48: 2
        blo   wid2
wid1:   ldi   r3, 1             ; 0x7E, 0x7F and the rest: 1
        bra   widd
wid2:   ldi   r3, 2
        bra   widd
wid3:   ldi   r3, 3
widd:   push  r1                ; the command byte to the outbox
        cmpi  r1, 0x80
        bhs   write

; ---- read: one byte per inbox byte (CHKSUM: the checksum), MSB first
        ldi   r5, 0             ; ones shifted out in this read
rbyte:  cmpi  r7, 0x7E
        bne   rpop
        mov   r4, r6            ; CHKSUM: send the checksum, no inbox byte
        bra   rgot
rpop:   pop   r4
rgot:   swap  r4                ; byte in r4[15:8], r4[7:0] = 0
        ldi   r2, 8
rbit:   shl   r4                ; C = the next bit
        wtr   SCLK              ; the rising edge that starts it
        wrc   DOUT
        adc   r5, r0            ; count the ones
        djnz  r2, rbit
        djnz  r3, rbyte
        mov   r6, r5            ; checksum = ones in this read
        jmp   idle              ; DOUT keeps the last bit until CS rises

; ---- write: data bytes sampled on falling edges, pushed as received
write:
wbyte:  ldi   r2, 8
wbit:   wtf   SCLK
        rdc   DIN
        rcl   r4
        djnz  r2, wbit
        push  r4
        djnz  r3, wbyte
        jmp   idle
