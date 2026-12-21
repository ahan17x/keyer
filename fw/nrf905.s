; nrf905.s: Keyer as the host MCU of a Nordic nRF905 on SPI (task T2-43).
;
; What it does. For every host message `n, b1 .. bn` in thread 0's inbox it
; runs three SPI transactions, each its own CSN-low period (KT43.2):
;   1. W_CONFIG from byte 3 (KT43.1, KT43.8): MOSI 03, n, n  (RX_PW = TX_PW = n)
;   2. W_TX_PAYLOAD (KT43.1):                 MOSI 20, b1 .. bn
;   3. R_RX_PAYLOAD (KT43.1):                 MOSI 24, then n bytes of 00
; and pushes to thread 0's outbox the status byte clocked in during the 24
; (KT43.3, KT43.4: reported as read) and the n RX payload bytes clocked in
; after it (KT43.5): n + 1 bytes per message, in order. The status bytes read
; during transactions 1 and 2 are discarded. Payload bytes are popped one at a
; time just before they are sent, so n may exceed the 16-byte inbox.
;
; Pins (bench set):
;   SCK  = uo5 (pin 21), output
;   MOSI = uo6 (pin 22), output
;   CSN  = uo7 (pin 23), output, active low
;   MISO = ui3 (pin 11), input, read through the two-cycle synchroniser
;
; Host interface: thread 0 only. Inbox: messages `n, b1 .. bn`, n = 1..32.
; Outbox: per message the R_RX_PAYLOAD status byte, then R1 .. Rn.
;
; Bus timing (SPI mode 0, MSB first, KT43.5, KT43.6). Every phase is HALF =
; CLK_HZ / 200000 cycles (5 us; SCK 100 kHz), on thread 0's timer:
;   - CSN is raised by the first instruction, before any SCK or MOSI activity
;     (KT43.15), and stays high HALF before the first CSN fall;
;   - SCK high HALF and low >= HALF; the first rise of every byte is HALF
;     after the SETT that starts the byte, which follows the CSN fall or the
;     last fall of the previous byte;
;   - MOSI changes 2 to 4 slots after an SCK fall (or after the SETT of a
;     byte), so only while SCK is low and about HALF before the next rise;
;   - MISO is sampled in the slot before the SCK rise (the level read is two
;     cycles older still);
;   - last SCK fall to CSN rise >= HALF; CSN high >= HALF before each fall.
; All of these are far inside KT43.7 (10 MHz, 40 ns phases, 500 ns CSN high).
;
; Limits. n must be 1..32 (KT43.8; KT43.13 forbids n = 0 for the decoder):
; a message with n = 0 is skipped (no transaction, nothing pushed); n > 32 is
; not checked and would be sent as is. A payload byte the host has not yet
; delivered stretches the SCK low time between bytes (never shortens a
; phase: each byte restarts the timer). The clock must be at least 2.4 MHz
; (HALF >= 12, so a phase of the bit loop fits); checked at 60, 50 and 8 MHz.
;
; Facts relied on (TASK.md): KT43.1, KT43.2, KT43.3, KT43.4, KT43.5, KT43.6,
; KT43.7, KT43.8, KT43.12 (a command is shown when CSN rises), KT43.13,
; KT43.15.

        .equ CLK_HZ, 60000000
        .equ HALF, CLK_HZ / 200000          ; one SCK phase, 5 us, in cycles
        .assert HALF >= 12, "clock too low: a 5 us phase must hold the bit loop"
        .assert HALF <= 65535, "clock too high for a 16-bit timer period"

        .equ SCK,  21                       ; uo5
        .equ MOSI, 22                       ; uo6
        .equ CSN,  23                       ; uo7
        .equ MISO, 11                       ; ui3

; r0 byte to send (shifted out of bit 15), r1 byte received, r2 bit count,
; r5 byte count, r6 n, r7 HALF (constant).

        .org 0
start:  set   CSN                   ; first pin write: CSN high before anything moves
        ldw   r7, HALF
        sett  r7
        waitd 1                     ; CSN high >= HALF before the first fall

msg:    pop   r6                    ; n
        cmpi  r6, 0
        beq   msg                   ; n = 0: nothing to do

        ; 1. W_CONFIG from byte 3: 03, n, n
        clr   CSN
        ldi   r0, 0x03
        call  xbyte
        mov   r0, r6
        call  xbyte
        mov   r0, r6
        call  xbyte
        call  csnup

        ; 2. W_TX_PAYLOAD: 20, b1 .. bn (popped as they are sent)
        clr   CSN
        ldi   r0, 0x20
        call  xbyte
        mov   r5, r6
txb:    pop   r0
        call  xbyte
        djnz  r5, txb               ; bound 32
        call  csnup

        ; 3. R_RX_PAYLOAD: 24 (status in), then n bytes in
        clr   CSN
        ldi   r0, 0x24
        call  xbyte
        push  r1                    ; status during the instruction byte
        mov   r5, r6
rxb:    ldi   r0, 0
        call  xbyte
        push  r1
        djnz  r5, rxb               ; bound 32
        call  csnup
        jmp   msg

; csnup: SCK is low. Wait HALF after the last SCK fall, raise CSN, keep it
; high HALF.
csnup:  sett  r7
        waitd 1                     ; last SCK fall to CSN rise >= HALF
        set   CSN
        sett  r7
        waitd 1                     ; CSN high >= HALF
        ret

; xbyte: shift r0[7:0] out on MOSI and r1[7:0] in from MISO, MSB first, mode 0.
; Entered and left with SCK low and CSN low. Restarts the timer, so the first
; rise is HALF after the SETT whatever happened before it.
xbyte:  swap  r0                    ; byte to bits 15:8
        ldi   r2, 8
        sett  r7
bit:    shl   r0                    ; C = next bit, MSB first
        wrc   MOSI                  ; MOSI changes while SCK is low
        waitd 1                     ; low phase
        rdc   MISO                  ; sample before the rise
        set   SCK
        rcl   r1                    ; r1 = r1 << 1 | MISO
        waitd 1                     ; high phase
        clr   SCK
        djnz  r2, bit
        ret
