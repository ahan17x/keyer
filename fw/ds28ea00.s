; ds28ea00.s: Keyer as a DS28EA00 1-Wire thermometer (the slave), standard speed.
;
; What it does. Answers every reset with a presence pulse, then takes a ROM
; command: 33h Read ROM sends the 8 ROM bytes (family 42h, the 6 serial bytes,
; their CRC-8); 55h Match ROM receives 64 bits and compares all of them with
; the ROM (a mismatch makes it silent until the next reset). After either it
; takes a function command: BEh Read Scratchpad sends the 8 scratchpad bytes
; and their CRC-8, then 1s (the line is left alone) until the next reset. Any
; other command: silent until the next reset. Data least significant bit first.
;
; Pin. uio4 (pin 4) only, open drain (OD 4 is the first instruction); it is
; only ever pulled low (presence pulses and 0 bits), never driven high, and
; never before the master's first reset. No other pin is touched.
;
; Host interface. Thread 0's inbox: 14 bytes per message, 6 serial bytes (ROM
; bytes 1 to 6, byte 1 first) then 8 scratchpad bytes (byte 0 first). The
; firmware polls the inbox whenever the bus is idle (every T_POLL us between
; slots) and loads a message as soon as its first byte arrives; it is used
; from the next reset on. Outbox unused.
;
; Threads. Thread 0 (started by the host) does the bus and keeps the ROM in
; r1..r4 (r1 = s1:42h, r2 = s3:s2, r3 = s5:s4, r4 = CRC:s6). One thread has no
; room for 14 bytes plus its working registers, so thread 0 starts thread 1,
; which keeps the scratchpad (r1..r4, its CRC in r5) and sends it when thread 0
; has received BEh. Thread 0 passes the 64 scratchpad bits to thread 1 when a
; message is loaded, one bit per handshake: it waits for thread 1 to halt
; (RDS bit 5), puts the bit in the serializer's holding-register-full flag
; (SERCFG 0 clears it, SERI sets it; the serializer stays in mode 0, off, so
; it drives no pin), and restarts thread 1, which reads the flag with SERST.
;
; Timing (per thread, timer tick = 1 us = US cycles):
;   presence: low T_PDH (30) after the reset's rise, for T_PDL (120);
;   write slots: sampled T_BIT (30) after the master's fall;
;   read slots, 0: pulled low in the slot after the fall is seen (under 1 us
;   at 8 MHz), released T_BIT (30) after the fall;
;   reset: a low that lasts T_RST (200) after the sample/release point, or
;   after the fall when idle (threshold about 200 to 235 us).
;   A message load takes about 300 us at 8 MHz, 60 us at 50 and 60 MHz (14
;   POPs, 64 handshakes, both CRCs), plus up to T_POLL to notice the first
;   byte; TASK.md gives 800 us between the last byte and the next reset.
;
; Limits. Standard speed only. A message must not arrive while a transaction
; is in progress (TASK.md: only while the bus is idle), and a master that
; resets in the middle of the scratchpad would see thread 1 treat that reset's
; fall as one more read slot (it then abandons the scratchpad). ROM commands 33h and 55h, function command BEh
; only (others: silent). CLK_HZ must be a whole number of MHz from 8 to 255.
; Uses both threads and the serializer's flag (mode 0) as described above.
;
; TASK.md facts relied on: KT3.1 (family 42h), KT3.2 (ROM CRC over 7 bytes),
; KT3.3 and KT3.4 (CRC-8 X^8+X^5+X^4+1, reflected form 8Ch, check value),
; KT3.5 (LSB first), KT3.6 to KT3.8 (commands 33h, 55h, BEh; scratchpad CRC),
; KT3.9 (1s after the scratchpad), KT3.10 (open drain with pull-up),
; KT3.11 (reset low 480 or more), KT3.12 and KT3.13 (presence 15 to 60 after
; the rise, 60 to 240 long), KT3.14 (master samples presence at 70),
; KT3.15 to KT3.17 (master's slot timing), KT3.18 (slave samples 15 to 60),
; KT3.19 (master releases a read slot after 5), KT3.20 (sigrok: a low under
; 15 is a 1, a presence fall at 60 or later is false).

        .equ    CLK_HZ, 60000000
        .assert CLK_HZ % 1000000 == 0, "CLK_HZ must be a whole number of MHz"
        .assert CLK_HZ >= 8000000, "CLK_HZ below 8 MHz is not supported"
        .assert CLK_HZ <= 255000000, "CLK_HZ above 255 MHz does not fit LDI"

        .equ    US, CLK_HZ / 1000000    ; timer period: one tick per us
        .equ    OW, 4                   ; uio4, the 1-Wire line
        .equ    T_BIT, 30               ; sample point and 0-bit release, us after the fall
        .equ    T_RST, 200              ; low this long past the sample point: a reset
        .equ    T_PDH, 30               ; presence: fall this long after the reset's rise
        .equ    T_PDL, 120              ; presence: low this long
        .equ    T_POLL, 50              ; idle: inbox poll interval

; ---------------------------------------------------------------- both threads
start:  od      OW                      ; open drain, released
        rds     r0
        andi    r0, 0x40                ; Z = 0 on thread 1
        ldi     r0, US
        sett    r0                      ; this thread's timer: 1 us ticks
        beq     t0_go
        jmp     t1_disp                 ; thread 1: wait for work
t0_go:  start                           ; thread 0: start thread 1 (it runs to t1_disp)

; ---------------------------------------------------------------- thread 0
; Idle (also "silent until the next reset"): load a message when one is in
; the inbox, otherwise watch the line for a reset.
idle:   bfne    load
        setd    T_POLL
        wt0t    OW
        bcs     idle                    ; nothing on the bus for T_POLL
        setd    T_RST
        wt1t    OW
        bcs     reset                   ; low for T_RST: a reset
        bra     idle

; A reset: wait for its end, then the presence pulse.
reset:  wt1     OW
        setd    T_PDH
        waitd   0
        clr     OW                      ; presence pulse
        setd    T_PDL
        waitd   0
        set     OW

; ROM command.
        call    rx8
        swap    r0
        cmpi    r0, 0x33
        beq     readrom
        cmpi    r0, 0x55
        bne     idle
        call    rx16                    ; Match ROM: all 64 bits
        cmp     r0, r1
        bne     idle
        call    rx16
        cmp     r0, r2
        bne     idle
        call    rx16
        cmp     r0, r3
        bne     idle
        call    rx16
        cmp     r0, r4
        bne     idle
        bra     func
readrom: mov    r0, r1                  ; Read ROM
        call    tx16
        mov     r0, r2
        call    tx16
        mov     r0, r3
        call    tx16
        mov     r0, r4
        call    tx16

; Function command.
func:   call    rx8
        swap    r0
        cmpi    r0, 0xBE
        bne     idle
        clc                             ; flag 0: thread 1 sends the scratchpad
        call    xbit
        bra     idle                    ; and thread 0 waits for the next reset

; Load a message: ROM in r1..r4, scratchpad to thread 1, both CRCs.
load:   pop     r1
        swap    r1
        ori     r1, 0x42                ; r1 = s1:42h (family code, KT3.1)
        pop     r2
        pop     r0
        swap    r0
        or      r2, r0                  ; r2 = s3:s2
        pop     r3
        pop     r0
        swap    r0
        or      r3, r0                  ; r3 = s5:s4
        pop     r4                      ; r4 = 00:s6
        setc                            ; flag 1: thread 1 receives 64 bits
        call    xbit
        ldi     r5, 8
ld_byte: pop    r0
        ldi     r6, 8
ld_bit: shr     r0                      ; C = next bit, LSB first
        call    xbit
        djnz    r6, ld_bit
        djnz    r5, ld_byte
        ldi     r5, 0                   ; ROM CRC over 42h, s1..s6 (KT3.2)
        xor     r5, r1
        call    crc16
        xor     r5, r2
        call    crc16
        xor     r5, r3
        call    crc16
        xor     r5, r4
        call    crc8
        swap    r5
        or      r4, r5                  ; r4 = CRC:s6
ld_wait: rds    r7                      ; until thread 1 has its CRC
        andi    r7, 0x20
        bne     ld_wait
        bra     idle

; Pass C to thread 1: wait until it has halted, set the flag to C, restart it.
xbit:   rds     r7
        andi    r7, 0x20                ; bit 5: thread 1 running
        bne     xbit
        sercfg  r7                      ; r7 = 0: serializer off, flag cleared
        bcc     xb_go
        seri    1                       ; flag set (mode 0: nothing is sent)
xb_go:  start
        ret

; ---------------------------------------------------------------- shared
; rx8 / rx16: receive 8 or 16 bits from write slots; r0 = the bits, first
; received in bit 0. Uses r6. A reset aborts (on_rst).
rx8:    ldi     r0, 0
        ldi     r6, 8
        bra     rxbits                  ; (the caller SWAPs: byte to the low half)
rx16:   ldi     r6, 16
rxbits: wt0     OW                      ; the master's fall
        setd    T_BIT
        waitd   0
        rdc     OW                      ; sample, T_BIT after the fall (KT3.18)
        rcr     r0
        setd    T_RST
        wt1t    OW
        bcs     on_rst
        djnz    r6, rxbits
        ret

; tx16 / txbits: send r6 bits of r0 in read slots, LSB first. Uses r6.
tx16:   ldi     r6, 16
txbits: shr     r0                      ; C = bit
        wt0     OW                      ; the master's fall
        wrc     OW                      ; 0: pull low now; 1: leave released
        setd    T_BIT
        waitd   0
        set     OW                      ; release, T_BIT after the fall
        setd    T_RST
        wt1t    OW
        bcs     on_rst
        djnz    r6, txbits
        ret

on_rst: rds     r7
        andi    r7, 0x40
        bne     t1_disp                 ; thread 1: abandon the scratchpad
        bra     reset

; CRC-8 (KT3.3), reflected: r5 = CRC in its low byte XOR the data; 16 or 8
; steps. Uses r6.
crc16:  ldi     r6, 16
        bra     crc_l
crc8:   ldi     r6, 8
crc_l:  shr     r5
        bcc     crc_n
        xori    r5, 0x8C
crc_n:  djnz    r6, crc_l
        ret

; ---------------------------------------------------------------- thread 1
; Halted until thread 0 restarts it; the flag says what for.
t1_disp: halt
        serst   r0
        shr     r0                      ; C = flag
        bcc     t1_send
        ldi     r6, 64                  ; receive the scratchpad, LSB of byte 0 first
t1_rx:  halt
        serst   r0
        shr     r0
        rcr     r4
        rcr     r3
        rcr     r2
        rcr     r1                      ; after 64: r1 = b1:b0 ... r4 = b7:b6
        djnz    r6, t1_rx
        ldi     r5, 0                   ; scratchpad CRC (KT3.8)
        xor     r5, r1
        call    crc16
        xor     r5, r2
        call    crc16
        xor     r5, r3
        call    crc16
        xor     r5, r4
        call    crc16
        bra     t1_disp

t1_send: mov    r0, r1                  ; 8 bytes, then the CRC
        call    tx16
        mov     r0, r2
        call    tx16
        mov     r0, r3
        call    tx16
        mov     r0, r4
        call    tx16
        mov     r0, r5
        ldi     r6, 8
        call    txbits
        bra     t1_disp                 ; then 1s: the line is left alone
