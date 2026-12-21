; spiflash.s -- Keyer as the SPI master of a 25-series NOR flash
; (Macronix MX25L1605D): for each host message it programs the bytes with
; Page Program, polls the status until the write is done, reads the bytes
; back and gives them to the host.  Thread 0 only; thread 1 is not used.
;
; What it does, per message, with no other frame in between:
;   1. WREN  (06h), a frame of its own                       (KT50.5)
;   2. PP    (02h, A23-16, A15-8, A7-0, n data bytes)        (KT50.6)
;   3. RDSR  (05h + one status byte), one frame per poll, repeated until
;      a status byte with WIP (bit 0) = 0 is read; at least one poll
;      (KT50.8/11, KT50.9); no fixed wait
;   4. READ  (03h, A23-16, A15-8, A7-0, then exactly n data bytes) (KT50.10)
;   5. push the n bytes read to thread 0's outbox, in order, after the
;      READ frame has ended (so a full outbox never stretches a frame).
;
; Pins:
;   CS#  = uio4 (pin 4), push-pull output, driven high before it is enabled
;          (SET then OEN: the pad never glitches low at start)
;   SCK  = uo5 (pin 21), output, idles low                    (KT50.3)
;   MOSI = uo6 (pin 22), output; 00h is sent in status and data bytes
;   MISO = ui3 (pin 11), input, sampled in SCK's high phase   (KT50.1/2/16)
;
; Host interface (thread 0):
;   inbox, per message: n (1..8), A23-16, A15-8, A7-0, then n data bytes
;          (the bytes never cross a 256-byte page; not checked here)
;   outbox: the n bytes read back, in order, per message.
;
; Timing (SPI mode 0, MSB first, KT50.1/2/3/4/12/13/14/16):
;   HALF = CLK_HZ / (2 * SCK_HZ) cycles; this thread's timer runs at
;   HALF cycles per tick and is restarted (SETT) at the start of every
;   byte, so every SCK phase is exactly HALF cycles, except the low phase
;   between two bytes, which is HALF plus the few slots of byte handling
;   (a POP of the next PP data byte, or storing a READ byte). CS# fall to
;   the first rise >= HALF, last rise to CS# rise >= HALF, CS# high >= HALF
;   between frames. MOSI changes a few cycles after SCK falls (or after the
;   byte's SETT), i.e. at least HALF - 8 cycles before the next rise.
;
; Limits:
;   - n must be 1..8; n = 0 or n > 8 is not supported (not checked).
;   - HALF must be at least 16 cycles and at most 255 (asserted), and
;     2 * HALF within the 100 us SCK period limit (asserted).
;   - A PP data byte is popped inside the PP frame; if the host has not
;     delivered it yet, SCK stays low until it arrives (the host feeds one
;     byte per 64 cycles, long before a byte time at 1 MHz).
;   - No timeout on the RDSR poll: a chip that never clears WIP is polled
;     for ever.
;
; TASK.md facts relied on: KT50.1/2/16, KT50.3, KT50.4, KT50.5, KT50.6,
; KT50.8/11, KT50.9, KT50.10, KT50.12, KT50.13/14; timing rules T1-T6.

        .equ CLK_HZ, 60000000
        .equ SCK_HZ, 1000000
        .equ HALF, CLK_HZ / (2 * SCK_HZ)

        .assert HALF >= 16, "SCK_HZ too high for CLK_HZ: HALF must be >= 16 cycles"
        .assert HALF <= 255, "SCK_HZ too low for CLK_HZ: HALF must be <= 255 cycles"
        .assert 2 * HALF <= CLK_HZ / 10000, "SCK period above 100 us"

        .equ CS,   uio4
        .equ SCK,  uo5
        .equ MOSI, uo6
        .equ MISO, ui3

        .equ CMD_WREN, 0x06
        .equ CMD_PP,   0x02
        .equ CMD_RDSR, 0x05
        .equ CMD_READ, 0x03

; Registers:
;   r0  byte to send / byte received (xfer)
;   r1  bit counter, HALF, scratch (xfer, csup, shift8)
;   r2..r5  64-bit chain of READ bytes (r2 most significant)
;   r3, r4, r5  address A23-16, A15-8, A7-0 (until the READ data phase)
;   r6  n
;   r7  byte counter

reset:
        set   CS                ; CS# output register high first ...
        oen   CS                ; ... then drive it
        clr   SCK
        clr   MOSI

main:
        pop   r6                ; n
        pop   r3                ; A23-16
        pop   r4                ; A15-8
        pop   r5                ; A7-0

        ; 1. WREN
        clr   CS
        ldi   r0, CMD_WREN
        call  xfer
        call  csup

        ; 2. PP
        clr   CS
        ldi   r0, CMD_PP
        call  xfer
        mov   r0, r3
        call  xfer
        mov   r0, r4
        call  xfer
        mov   r0, r5
        call  xfer
        mov   r7, r6
pp_loop:
        pop   r0                ; next data byte (SCK low meanwhile)
        call  xfer
        djnz  r7, pp_loop       ; bound 8
        call  csup

        ; 3. RDSR, one frame per poll, until WIP = 0
poll:
        clr   CS
        ldi   r0, CMD_RDSR
        call  xfer
        ldi   r0, 0
        call  xfer              ; r0 = status byte
        call  csup
        andi  r0, 1             ; WIP
        bne   poll

        ; 4. READ
        clr   CS
        ldi   r0, CMD_READ
        call  xfer
        mov   r0, r3
        call  xfer
        mov   r0, r4
        call  xfer
        mov   r0, r5
        call  xfer
        mov   r7, r6
rd_loop:
        ldi   r0, 0
        call  xfer              ; r0 = data byte
        call  shift8            ; chain <<= 8 (low byte of r5 becomes 0)
        or    r5, r0
        djnz  r7, rd_loop       ; bound 8
        call  csup

        ; 5. push the n bytes, oldest first
        ldi   r7, 8
        sub   r7, r6            ; 8 - n byte positions to drop
        beq   push_go
align:
        call  shift8
        djnz  r7, align         ; bound 7
push_go:
        mov   r7, r6
push_loop:
        mov   r0, r2
        swap  r0                ; low byte = r2[15:8], the oldest byte
        push  r0
        call  shift8
        djnz  r7, push_loop     ; bound 8
        jmp   main

; xfer: one SPI byte, mode 0, MSB first. In: r0 = byte to send (bits 15:8
; zero), SCK low, CS# low. Out: r0 = byte received (zero-extended), SCK
; low. Uses r1. The byte to send is bit-reversed so that bit 0 is the next
; bit out (OUTR); each received bit enters at bit 15 through RCR, which
; shifts the sent bit out.
xfer:
        rev8  r0                ; bit 0 = MSB to send first
        ldi   r1, HALF
        sett  r1                ; low phase: first rise HALF cycles from here
        ldi   r1, 8
xf_bit:
        outr  MOSI, r0          ; MOSI while SCK is low
        waitd 1
        set   SCK               ; rise: the chip samples MOSI
        rdc   MISO              ; C = MISO (stable since the last fall)
        rcr   r0                ; MISO into bit 15, sent bit out
        waitd 1
        clr   SCK               ; fall: the chip shifts out its next bit
        djnz  r1, xf_bit
        swap  r0                ; received bits, reversed, in bits 7:0
        rev8  r0                ; r0 = received byte, MSB first
        ret

; csup: end a frame. SCK is low. CS# goes high and stays high for HALF
; cycles (T5) before the next frame may start. Keeps r0. Uses r1.
csup:
        set   CS
        ldi   r1, HALF
        sett  r1
        waitd 1
        ret

; shift8: the 64-bit chain r2:r3:r4:r5 shifted left by 8 bits, zeros in.
; Uses r1.
shift8:
        ldi   r1, 8
sh_bit:
        shl   r5
        rcl   r4
        rcl   r3
        rcl   r2
        djnz  r1, sh_bit
        ret
