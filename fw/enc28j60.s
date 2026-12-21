; enc28j60.s: Keyer as the SPI host of a Microchip ENC28J60 Ethernet controller.
;
; What it does. Thread 0 reads commands from its inbox and plays each one
; on the SPI bus as one CS window (mode 0,0, MSB first, 8-bit words), adding
; a bank select (WCR ECON1, bytes 5F bank, one window of its own) before a
; register command for 00h-19h when the controller is not already in that
; bank. Bytes read from the controller go to the outbox.
;
; Pins. CS uio4 (push-pull, driven high from the start: SET then OEN, so it
;   never falls before the first command), SCK uo5, MOSI uo6, MISO ui3.
;
; Host interface (thread 0 inbox -> SPI, outbox <- reply bytes):
;   FF                      SRC alone; then CS high for at least 1 ms; bank := 0
;   000aaaaa bank           RCR (3 bytes when MAC/MII: bank 2 00h-19h, bank 3
;                           00h-05h and 0Ah; else 2); outbox: the value only
;   010aaaaa bank value     WCR
;   100aaaaa bank mask      BFS          101aaaaa bank mask   BFC
;   3A n (1-8)              RBM: 3Ah then n bytes in one window; outbox: n bytes
;   7A n (1-8) d1..dn       WBM: 7Ah, d1..dn in one window
;   For 1Bh-1Fh the bank byte is ignored (no bank select).
;
; Timing. The SCK half period is H = CLK_HZ / (2 * SCK_HZ) cycles, the
; period of this thread's timer; every SCK edge is the instruction after a
; WAITD 1, so rise-to-fall and fall-to-rise are H +- 1 cycles. Each byte, CS
; fall and CS rise restarts the timer (SETT) after the previous edge, so CS
; fall to first rise, last fall to CS rise, the gap between bytes and CS high
; between windows are all at least H cycles. MOSI changes one slot after the
; fall (SCK low) and at least two slots before the rise. MISO is read two
; slots after the rise (the pin is seen two cycles late, so this reads the
; level after the rise) and before the fall. After the SRC window the timer
; runs one tick of CLK_HZ / 1000 * 33 / 32 cycles before anything else: CS
; stays high for more than 1 ms (1.03 ms plus a CS-high H).
;
; Limits. CLK_HZ / 1000 * 33 / 32 must fit the 16-bit timer (CLK_HZ <= 63.5 MHz),
; H >= 10 (the bit loop needs 5 slots per half period) and SCK_HZ <= 20 MHz.
; n in RBM/WBM is trusted to be 1-8 (0 would be taken as 256). Commands
; other than the table are not expected; an unknown byte 0 is treated as a
; 3-byte register write.
;
; Facts relied on (TASK.md): KT33.1, KT33.2 (mode 0, SI on rises, SO on
; falls, CS low for the whole command), KT33.3 (command bytes), KT33.4 and
; KT33.5 (banks, ECON1 at 1Fh, bank 0 after SRC), KT33.6 (dummy byte for
; MAC/MII reads), KT33.8 (RBM/WBM auto-increment), KT33.9 (whole bytes),
; KT33.10 (BFS/BFC on ETH registers only), KT33.11 to KT33.14 (SCK rate and
; setup/hold times, met by the H - 2 cycle rule), KT33.15 (1 ms after SRC).

        .equ CLK_HZ, 60000000
        .equ SCK_HZ, 1000000
        .equ H, CLK_HZ / (2 * SCK_HZ)        ; SCK half period, cycles
        .equ MS, CLK_HZ / 1000               ; 1 ms, cycles
        .equ MSW, MS + MS / 32               ; wait after SRC: 1 ms plus 3%

        .assert H >= 10, "SCK half period below 10 cycles"
        .assert SCK_HZ <= 20000000, "SCK above 20 MHz (KT33.11)"
        .assert MSW <= 65535, "1 ms does not fit the 16-bit timer"

        .equ CS, uio4
        .equ SCK, uo5
        .equ MOSI, uo6
        .equ MISO, ui3

; r0 SPI byte, r1 command byte, r2 bit count, r3 bank/value/count,
; r4 register address, r5 scratch, r6 controller's bank, r7 = H.

start:
        set     CS                  ; CS high before it is driven
        oen     CS
        ldw     r7, H
        ldi     r6, 0xFF            ; bank unknown until the first SRC

main:
        pop     r1                  ; byte 0 of the next command (CS high)
        cmpi    r1, 0xFF
        beq     do_src
        cmpi    r1, 0x3A
        beq     do_rbm
        cmpi    r1, 0x7A
        beq     do_wbm

        ; register command: byte 0, bank, [value]
        pop     r3                  ; bank
        mov     r4, r1
        andi    r4, 0x1F            ; register address
        cmpi    r4, 0x1A
        bcc     nobank              ; 1Ah-1Fh: in every bank
        cmp     r3, r6
        beq     nobank              ; already there
        call    cs_lo               ; WCR ECON1 bank
        ldi     r0, 0x5F
        call    xfer
        mov     r0, r3
        call    xfer
        call    cs_hi
        mov     r6, r3
nobank:
        mov     r5, r1
        andi    r5, 0xE0
        bne     regwr               ; WCR, BFS, BFC

        ; RCR
        call    cs_lo
        mov     r0, r1
        call    xfer
        cmpi    r4, 0x1A
        bcc     rcr2                ; 1Ah-1Fh: ETH
        cmpi    r6, 2
        beq     rcr3                ; bank 2 00h-19h: MAC/MII
        cmpi    r6, 3
        bne     rcr2
        cmpi    r4, 0x0A
        beq     rcr3                ; bank 3 0Ah
        cmpi    r4, 6
        bcc     rcr2                ; bank 3 06h-19h other than 0Ah: ETH
rcr3:
        ldi     r0, 0               ; dummy byte, discarded
        call    xfer
rcr2:
        ldi     r0, 0
        call    xfer
        mov     r5, r0
        call    cs_hi
        push    r5
        jmp     main

regwr:
        pop     r3                  ; value or mask
        call    cs_lo
        mov     r0, r1
        call    xfer
        mov     r0, r3
        call    xfer
        call    cs_hi
        jmp     main

do_src:
        call    cs_lo
        ldi     r0, 0xFF
        call    xfer
        call    cs_hi
        ldw     r5, MSW
        sett    r5                  ; CS stays high at least 1 ms (KT33.15)
        waitd   1
        ldi     r6, 0               ; bank 0 after reset (KT33.5)
        jmp     main

do_rbm:
        pop     r3                  ; n
        call    cs_lo
        ldi     r0, 0x3A
        call    xfer
rbm_l:
        ldi     r0, 0
        call    xfer
        push    r0
        dec     r3
        bne     rbm_l               ; bound 8
        call    cs_hi
        jmp     main

do_wbm:
        pop     r3                  ; n
        call    cs_lo
        ldi     r0, 0x7A
        call    xfer
wbm_l:
        pop     r0                  ; next data byte (SCK low while waiting)
        call    xfer
        dec     r3
        bne     wbm_l               ; bound 8
        call    cs_hi
        jmp     main

; CS fall at least H cycles after the instruction that called (after the
; previous CS rise).
cs_lo:
        sett    r7
        waitd   1
        clr     CS
        ret

; CS rise at least H cycles after the last SCK fall.
cs_hi:
        sett    r7
        waitd   1
        set     CS
        ret

; One byte: r0 (zero high byte) out on MOSI, the byte read on MISO back in
; r0. SCK low on entry and exit. The first rise is at least H cycles after
; the SETT, so after the previous SCK fall or the CS fall.
xfer:
        swap    r0                  ; tx byte in bits 15:8
        shl     r0                  ; C = bit 7
        ldi     r2, 8
        sett    r7
xb:
        wrc     MOSI                ; SCK low
        waitd   1
        set     SCK                 ; rise: the controller samples MOSI
        nop
        rdc     MISO                ; C = MISO as seen after the rise
        waitd   1
        clr     SCK                 ; fall: the controller changes MISO
        rcl     r0                  ; rx bit in, next tx bit to C
        djnz    r2, xb
        andi    r0, 0xFF
        ret
