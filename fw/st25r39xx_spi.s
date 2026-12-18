; st25r39xx_spi.s: Keyer as the SPI master of an ST25R3916 NFC reader (T2-17).
;
; What it does. Thread 0 takes transactions from its inbox, clocks each out
; as one BSS frame (SPI mode 1: CPOL 0, CPHA 1, MSB first, 8 bits) and pushes
; every byte read on MISO during a read to its outbox.
;
; Pins. SCLK uo5 (pin 21), MOSI uo6 (22), BSS uo7 (23, chip select, active
; low): outputs. MISO ui3 (pin index 11): input.
;
; Host interface (thread 0). Inbox, one transaction after another, starting
; with the mode byte as it goes on the wire:
;   write  00-3F, 80, A0, A8, AC: count N (1..8), N data bytes.
;          Frame: mode, N data bytes.
;   read   40-7F, 9F, BF: count N (1..8). Frame: mode, N bytes clocked with
;          MOSI 0; the N bytes read on MISO go to the outbox, in order.
;   direct command C0-E8: nothing follows. Frame: that byte alone (KT17.7).
;   FB / FC prefix: then a write or read (mode 00-7F) as above.
;          Frame: prefix, mode, data (KT17.5, KT17.6).
; Outbox: only the bytes read, in order.
;
; Timing. The thread timer ticks every H = CLK_HZ / 500000 cycles (one half
; period of a 250 kHz SCLK). Each byte restarts the timer (SETT), so the low
; phase before a byte's first rise is at least H; every other phase is H to
; within a cycle. MOSI is written one slot before SCLK rises, and MISO is read
; one slot before SCLK falls (KT17.1, KT17.9). BSS falls at least H before
; the first rise, rises at least H after the last fall and stays high at
; least H; SCLK is low whenever BSS moves. BSS is raised first thing after
; reset with SCLK low.
;
; Limits. Counts must be 1..8 as TASK.md says (a count of 0 would be taken as
; 65536 by DJNZ). Mode bytes other than those above are not expected; any
; byte 80-BF whose low five bits are not 1F is treated as a write, and any
; C0-FA as a direct command. The outbox push blocks if the host does not
; drain it (the frame waits with SCLK low). H must be at least 16 cycles
; (CLK_HZ >= 8 MHz) for the bit loop to keep its phases at H.
;
; Facts relied on (TASK.md, from ST DS12484 Rev 8): KT17.1 (mode 1, BSS
; active low, MISO changes on the rise), KT17.2 (8 clocks per byte, MSB
; first, whole-byte frames), KT17.3, KT17.4 (mode byte classes), KT17.5,
; KT17.6 (FB/FC prefix), KT17.7 (a direct command alone in its frame),
; KT17.8, KT17.10 (minimum timings only; 250 kHz is Keyer's choice), KT17.9
; (MISO valid within 70 ns of the rise), KT17.14 (MISO tristate outside read
; data, forwarded unchanged).

        .equ    CLK_HZ, 60000000
        .equ    H, CLK_HZ / 500000      ; cycles per SCLK half period
        .equ    SCLK, uo5
        .equ    MOSI, uo6
        .equ    BSS, uo7
        .equ    MISO, ui3

        .assert H >= 16
        .assert H <= 65535

; registers: r0 byte to send / mode, r1 shift out, r2 shift in, r3 bit count,
; r4 byte count, r5 mode copy, r7 = H

start:
        set     BSS                     ; rule 6: BSS high first, SCLK low
        ldw     r7, H
        sett    r7
        waitd   1                       ; BSS high at least H before frame 1

txn:
        pop     r0                      ; mode byte (or prefix)
        clr     BSS                     ; frame starts; SCLK is low
        call    xfer                    ; send it
        cmpi    r0, 0xFB
        bcc     prefix                  ; FB, FC: a register access follows
        cmpi    r0, 0xC0
        bcc     endframe                ; direct command: one byte alone
classify:
        cmpi    r0, 0x40
        bcs     write                   ; 00-3F register write
        cmpi    r0, 0x80
        bcs     read                    ; 40-7F register read
        mov     r5, r0
        andi    r5, 0x1F
        cmpi    r5, 0x1F
        beq     read                    ; 9F FIFO read, BF PT_memory read
write:                                  ; 00-3F, 80, A0, A8, AC
        pop     r4                      ; count
wloop:
        pop     r0
        call    xfer
        djnz    r4, wloop
        jmp     endframe
read:
        pop     r4                      ; count
rloop:
        ldi     r0, 0                   ; MOSI is free during read data
        call    xfer
        push    r2
        djnz    r4, rloop
endframe:
        sett    r7
        waitd   1                       ; last fall to BSS rise: at least H
        set     BSS
        waitd   1                       ; BSS high at least H
        jmp     txn

prefix:
        pop     r0                      ; register mode byte 00-7F
        call    xfer
        jmp     classify

; xfer: clock out r0[7:0] MSB first, read MISO into r2. Enters and leaves
; with SCLK low. Uses r1, r2, r3; leaves r0 and r4 alone.
xfer:
        mov     r1, r0
        swap    r1                      ; byte to bits 15:8 (r0 is 0..255)
        ldi     r3, 8
        sett    r7                      ; low phase before the first rise >= H
        shl     r1                      ; C = bit 7
xbit:
        waitd   1                       ; end of the low phase
        wrc     MOSI                    ; data bit, one slot before the rise
        set     SCLK                    ; rise: the chip drives MISO
        waitd   1                       ; end of the high phase
        rdc     MISO                    ; sample just before the fall
        clr     SCLK                    ; fall: the chip samples MOSI
        rcl     r2
        shl     r1                      ; C = next bit
        djnz    r3, xbit
        andi    r2, 0xFF
        ret
