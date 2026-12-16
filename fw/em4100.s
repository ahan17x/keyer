; em4100.s: Keyer plays an EM4100 read-only RFID tag (TASK.md, task 15).
;
; What it does: for every 5 bytes in thread 0's inbox it sends one EM4100
; tag on uo5, Manchester coded at RF/64 and 125 kHz (bit 512 us, half bit
; 256 us): one lead-in bit 0 (the stop bit of the tag's loop, K15.9,
; K15.15), then the 64-bit frame of K15.5 to K15.7: 9 header ones, 10 rows
; of 4 data bits and an even row parity bit, 4 even column parity bits and
; a stop bit 0. After the stop bit's low half the line goes high and
; rests (K15.16). Each tag is sent once, in inbox order.
;
; Pins: uo5 (pin 21) is the modulator control signal of K15.11: a 1 is low
; then high, a 0 high then low; low means modulation on. Rest level high.
; uo5 is set high by the first instruction. No other pin is used.
;
; Host interface: inbox of thread 0, 5 bytes per tag, back to back: byte 0
; the version/customer ID (rows 1 and 2), bytes 1 to 4 the 32 data bits
; (rows 3 to 10), most significant bit first (byte 0 bit 7 is the first
; bit of row 1, byte 4 bit 0 the last bit of row 10). Between tags the
; firmware waits at rest (high) in POP for the next 5 bytes. Outbox unused.
; Thread 1 is not used.
;
; Timing: the thread timer ticks every half bit, HALF = CLK_HZ * 32 / 125000
; cycles (15360 at 60 MHz, 12800 at 50 MHz, 256 at 1 MHz). Every level is
; computed first and written one slot after its tick (WAITD 1, then WRC or
; SET), so every pulse is a whole number of timer periods. The timer is
; restarted (SETT) once per tag after its 5 bytes are popped; the line then
; rests high 3 half bits (1.5 bit times) before the lead-in bit starts, so
; the first tag starts about 1.5 bit times after the firmware starts and
; each later tag about 1.5 bit times (plus the POPs) after the end of the
; one before: rest >= 1 bit and < 2 bits. A tag on the wire is 65 bits
; (33.28 ms); with the rest, 66.5 bit times per tag.
;
; Limits: CLK_HZ must make HALF fit 16 bits and leave the loop its slots:
; 64 <= HALF <= 65535, i.e. about 250 kHz to 255 MHz. HALF is rounded
; down: exact when CLK_HZ is a multiple of 125000 / 32 Hz (60 MHz, 50 MHz,
; 1 MHz are). A tag whose bytes arrive late starts 1.5 bit times after its
; fifth byte; a tag is never split.
;
; TASK.md facts relied on: K15.4 (RF/64, 512 us bit), K15.5 to K15.7 (frame
; layout and parities), K15.8 (ID in rows 1-2), K15.9 (stop bit before
; header, hence the lead-in), K15.10/K15.11 (Manchester polarity, low =
; modulation on), K15.15/K15.16 (decoder: first edge after rest is a
; mid-bit edge; a bit is put out at the next edge, hence the line goes
; high after the stop bit).

        .equ  CLK_HZ, 60000000
        .equ  HALF, CLK_HZ * 32 / 125000      ; cycles per half bit (256 us)
        .equ  TX, uo5                         ; pin 21, modulator control
        .assert HALF <= 65535, "CLK_HZ too high: half bit does not fit the timer"
        .assert HALF >= 64, "CLK_HZ too low: no slots left between half bits"

; Registers: r0 scratch (bit value in sendbit), r1:r2:r3 the 48-bit chain
; {byte0, byte1, byte2, byte3, byte4, colparity<<4 | 0}, shifted out MSB
; first, r4 row counter, r5 bit counter, r6 column parity, r7 row parity.

start:  set   TX                    ; rest level high before anything else
tag:    pop   r1                    ; byte 0 (blocks at rest between tags)
        mov   r6, r1                ; r6 = XOR of the five bytes
        swap  r1
        pop   r0                    ; byte 1
        xor   r6, r0
        or    r1, r0                ; r1 = byte0:byte1
        pop   r2                    ; byte 2
        xor   r6, r2
        swap  r2
        pop   r0                    ; byte 3
        xor   r6, r0
        or    r2, r0                ; r2 = byte2:byte3
        pop   r3                    ; byte 4
        xor   r6, r3
        swap  r3                    ; r3 = byte4:00
        mov   r0, r6                ; column parity = high nibble ^ low nibble
        shr   r0
        shr   r0
        shr   r0
        shr   r0
        xor   r6, r0
        andi  r6, 0x0F
        shl   r6
        shl   r6
        shl   r6
        shl   r6                    ; r6 = colparity << 4, stop bit 0 below
        or    r3, r6                ; r3 = byte4 : colparity, 0000

        ldw   r0, HALF
        sett  r0                    ; tick every half bit from here
        waitd 2                     ; rest: with the lead-in's call, 3 half bits

        clc                         ; lead-in bit 0 (stop bit of the loop)
        call  sendbit

        ldi   r5, 9                 ; header: nine ones
hdr:    setc
        call  sendbit
        djnz  r5, hdr

        ldi   r4, 10                ; ten rows
row:    ldi   r7, 0                 ; row parity
        ldi   r5, 4
dbit:   shl   r3                    ; C = next data bit, MSB first
        rcl   r2
        rcl   r1
        call  sendbit
        djnz  r5, dbit
        shr   r7                    ; C = even parity of the row
        call  sendbit
        djnz  r4, row

        ldi   r5, 5                 ; four column parity bits and the stop bit 0
cbit:   shl   r3
        rcl   r2
        rcl   r1
        call  sendbit
        djnz  r5, cbit

        waitd 1                     ; end of the stop bit's low half
        set   TX                    ; rest high (K15.16)
        jmp   tag

; sendbit: send the bit in C as two half bits on the timer grid.
; First half !C, second half C (a 1 is low then high). r7 ^= bit.
; Uses r0. Each WRC lands one slot after its tick.
sendbit:
        ldi   r0, 0
        rcl   r0                    ; r0 = bit
        xor   r7, r0                ; row parity
        cmpi  r0, 1                 ; C = (bit == 0) = first half level
        waitd 1
        wrc   TX                    ; bit start
        shr   r0                    ; C = bit = second half level
        waitd 1
        wrc   TX                    ; mid-bit edge
        ret
