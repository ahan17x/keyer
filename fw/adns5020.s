; adns5020.s -- Keyer as the micro-controller on an Avago ADNS-5020 mouse
; sensor's three-wire serial port (task T2-24).
;
; What it does. Thread 0 takes transactions from its inbox, one at a time,
; in order: a command byte C, then one data byte if C bit 7 = 1 (write).
; It frames each with NCS low, clocks C out MSB first (SPI mode 3: SCLK
; idles high, each bit is a falling edge then a rising edge, SDIO changes
; just after the falling edge), then either clocks the data byte out
; (write) or releases SDIO and clocks in the byte the sensor drives
; (read), sampling SDIO at each rising edge, and pushes the read byte to
; thread 0's outbox. Nothing is pushed for a write. Thread 1 is unused.
;
; Pins (uio, pulled up, high from reset):
;   uio4 SDIO  push-pull; driven only from NCS fall to the end of a write,
;              or to 2 us after a read's address byte (output set to 1
;              before the driver is enabled); released otherwise
;   uio5 SCLK  push-pull, output set to 1 before its driver is enabled
;   uio6 NCS   push-pull, output set to 1 before its driver is enabled
;
; Host interface: thread 0 inbox = C [, D if C bit 7 = 1], back to back;
; thread 0 outbox = one byte per read, in order.
;
; Timing (H = half SCLK period = 2 us, timer period HALF = CLK_HZ / 500 kHz
; cycles; every SCLK and NCS edge is the instruction right after a WAITD,
; so edge-to-edge times are whole multiples of H):
;   NCS falls, H later the first SCLK fall (T3); SCLK low H, high H (T1);
;   write: no extra gap between the bytes (high phase H >= 1.96 us, T2);
;   read: SDIO released H after the address's 8th rising edge (T6), the
;   data byte's first fall 3H = 6 us after it (T2, KT24.8 tSRAD 4 us);
;   NCS rises 11H = 22 us after a write's 16th rising edge (T4, KT24.10)
;   and 2H = 4 us after a read's; NCS then stays high at least H plus a few
;   slots (T5); after a write SDIO is released H after NCS rises (T8: never
;   driven from a read's data byte to 500 ns after its NCS rise).
;   A transaction is 64 us from NCS fall to the 16th rising edge, so tSWW
;   30 us and tSWR 20 us (T7) always hold.
;
; Limits: SCLK fixed at 250 kHz. HALF is rounded to whole cycles, so the
; clock must be at least 12.5 MHz for a half period within 2 % of 2 us
; (exact at 60 and 50 MHz). The outbox push blocks while the outbox is
; full (the host must drain it); a write's data byte is popped before NCS
; falls, so a transaction never waits on the host once started. No
; power-down / reset handling (KT24.13 not used, per TASK.md).
;
; TASK.md facts relied on: KT24.1, KT24.2, KT24.3, KT24.4, KT24.5, KT24.6,
; KT24.7, KT24.8, KT24.9, KT24.10, KT24.11, KT24.15; timing rules T0-T8.

        .equ CLK_HZ, 60000000
        .equ HALF, (CLK_HZ + 250000) / 500000   ; cycles per 2 us half period
        .assert CLK_HZ >= 12500000, "HALF must be within 2 % of 2 us"
        .assert HALF <= 65535, "timer period is 16 bits"

        .equ SDIO, 4
        .equ SCLK, 5
        .equ NCS, 6

start:
        set   SCLK              ; output 1 before the driver (no low glitch)
        set   NCS
        oen   SCLK
        oen   NCS
        set   SDIO              ; push-pull, output 1, driver off (released)

next:
        pop   r0                ; command byte C
        mov   r3, r0
        andi  r3, 0x80          ; r3 = 0x80 write, 0 read
        beq   go
        pop   r4                ; write: its data byte, before NCS falls
go:
        swap  r0                ; C into bits 15:8 for SHL
        ldw   r7, HALF
        sett  r7                ; tick every H from here
        clr   NCS               ; NCS falls
        oen   SDIO              ; drive SDIO (still 1: no change on the pad)
        ldi   r1, 8
cbit:
        waitd 1
        clr   SCLK              ; falling edge
        shl   r0
        wrc   SDIO              ; next bit, just after the fall
        waitd 1
        set   SCLK              ; rising edge (the sensor samples)
        djnz  r1, cbit
        cmpi  r3, 0
        beq   read

        ; write: the data byte, no gap
        mov   r0, r4
        swap  r0
        ldi   r1, 8
wbit:
        waitd 1
        clr   SCLK
        shl   r0
        wrc   SDIO
        waitd 1
        set   SCLK
        djnz  r1, wbit
        waitd 11                ; 22 us after the 16th rising edge
        bra   done

read:
        waitd 1
        oef   SDIO              ; release, 2 us after the 8th rising edge
        waitd 1
        ldi   r1, 8
rbit:
        waitd 1
        clr   SCLK              ; first one 6 us after the 8th rising edge
        waitd 1
        set   SCLK
        rdc   SDIO              ; sensor bit, stable around the rising edge
        rcl   r2
        djnz  r1, rbit
        waitd 2                 ; 4 us after the 16th rising edge

done:
        set   NCS               ; NCS rises
        waitd 1                 ; NCS high at least H before the next fall
        oef   SDIO              ; release SDIO after a write
        set   SDIO              ; output 1 for the next enable
        cmpi  r3, 0
        bne   next
        push  r2                ; read: the byte to the outbox
        bra   next
