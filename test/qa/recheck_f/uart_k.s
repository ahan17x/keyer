; Full-duplex UART, 8N1.
;   Thread 0: transmits bytes from its inbox on TX.
;   Thread 1: receives bytes on RX into its outbox.
; Host: load, set PC1 = rx_init, run both threads.
;
; BAUD_DIV = core clock / baud, rounded to the nearest cycle (minimum 12):
; 115200 baud is 434 at 50 MHz (+0.006%) and 521 at 60 MHz (-0.03%),
; docs/FACTS.md P2. CLK_HZ and BAUD are set at load time (keyerasm -D,
; DECISIONS D-063).
; RX samples each bit 1.5 periods after the start edge, then every period.
; The receive stream is marked as POSIX termios marks it with PARMRK set
; (docs/FACTS_PROTOCOLS.md OC10): a byte whose stop bit is low arrives as
; 0xFF 0x00 byte, a data byte 0xFF as 0xFF 0xFF, every other byte as
; itself. tools/keyerhost.py uart_unmark() reads it back. Before 2026-12-21
; a framing error was not reported at all (docs/outside_cores.md, B2).
;
; Note on pins: push-pull outputs drive 0 after reset, so an active-low
; signal (a chip select, for instance) should live on a uio pin with an
; external pull-up, which is tri-stated at reset. TX idles high only once
; thread 0 has started.

.equ CLK_HZ, 60000000   ; default the hardened clock (D-066); keyerasm -D sets another (D-063)
.equ BAUD, 115200
.equ BAUD_DIV, (CLK_HZ + BAUD / 2) / BAUD
.assert BAUD_DIV >= 12, "uart.s: BAUD_DIV below 12 (clock too slow for this baud)"
.equ TX, uo2
.equ RX, ui3

; ---------------------------------------------------------------- thread 0
tx_init:
        ldw   r1, BAUD_DIV
        set   TX                ; idle high
tx_loop:
        pop   r0
        cmpi  r0, 'K'
        bne   notk
        ldi   r0, 'k'
notk:   ;                ; next byte from the host
        ldih  r0, 0xFF          ; ones above the data: stop bit and idle
        shl   r0                ; bit 0 = start bit (0), bits 8:1 = data, bit 9 = stop
        ldi   r2, 10            ; start + 8 data + stop
        sett  r1                ; restart the bit timer
        waitd 1                   ; align with the tick grid
        rcr   r0                ; first bit (the start bit) into C
tx_bit:
        wrc   TX                ; drive it: always two slots after a tick
        rcr   r0                ; prepare the next bit (LSB first); DJNZ keeps C
        waitd 1
        djnz  r2, tx_bit
        bra   tx_loop

; ---------------------------------------------------------------- thread 1
rx_init:
        ldw   r1, BAUD_DIV
        ldw   r3, BAUD_DIV + BAUD_DIV / 2 - 8   ; -8 compensates edge-detect, SETT and slot skew
rx_loop:
        wtf   RX                ; start bit edge
        sett  r3                ; 1.5 periods to the middle of bit 0
        ldi   r2, 8
        ldi   r0, 0
        waitd 1
        sett  r1                ; one period per bit from here
rx_bit:
        rdc   RX                ; sample
        rcr   r0                ; shift in at the top; after 8 bits the byte is in r0[15:8]
        waitd 1
        djnz  r2, rx_bit
        swap  r0
        rdc   RX                ; stop bit should be 1
        bcc   rx_frame_error
        cmpi  r0, 0xFF
        bne   rx_push
        push  r0                ; a data byte 0xFF goes out as 0xFF 0xFF
rx_push:
        push  r0
        bra   rx_loop
rx_frame_error:
        ldi   r4, 0xFF          ; a low stop bit: 0xFF 0x00, then the byte
        push  r4
        ldi   r4, 0
        push  r4
        push  r0
        bra   rx_loop
