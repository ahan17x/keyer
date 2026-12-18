; pan1321.s: Keyer as the host of a Panasonic PAN1321 Bluetooth module (SPP AT
; firmware), sending each host message as an AT+JSDA Send Data Request.
;
; What it does. Sets TX high (idle) as its first instruction, receives the
; module's start-up line `ROK` CR LF on RX and forwards it to the outbox; then
; for each message from the host sends `AT+JSDA=` + the length as three decimal
; digits + `,` + the data bytes + CR LF on TX (8N1, 115200 baud, LSB first),
; and receives the module's reply line (every byte up to and including LF,
; `OK` CR LF or `ERR=-2` CR LF), forwarding each byte to the outbox before it
; starts the next command. Either reply goes on to the next message.
;
; Pins. TX = uo5 (pin 21), push-pull output, host to module, idle high.
;       RX = ui3 (pin 11), input, module to host, idle high.
;       RTS/CTS are not wired; every other pin stays as reset leaves it.
;
; Host interface (thread 0 only; thread 1 is never started).
;   Inbox:  per message one byte n (1 to 16), then its n data bytes.
;   Outbox: every byte received on RX, in order, CR and LF included.
;
; Limits. n must be 1 to 16 (two digits are formed only for 0 to 19; the
; leading digit is always '0'). Data bytes are sent as given (no escaping);
; the decoder needs them free of CR, LF and ','. Received framing errors are
; not detected (the stop bit is sampled but not checked). Thread 0 blocks on
; POP when the inbox is empty and waits for ever for a reply that never comes
; (there is no timeout). Baud divisors are rounded from CLK_HZ: 60 MHz 521
; cycles a bit (+0.03 %), 50 MHz 434 (+0.01 %), 12 MHz 104 (+0.16 %).
;
; Timing. Transmit: the timer runs at one tick a bit (SETT PER once a
; command); every TX edge is the instruction after a WAITD, so each frame's
; edges lie on the tick grid; each byte starts with SETD 1 + WAITD 1, so a
; start edge is at least 11 bits after the previous one (a 2-bit stop). Receive: WTF finds
; the start edge, SETT HALF (half a bit), data bits sampled at 1.5, 2.5, ...
; 8.5 bits, the stop bit at 9.5 bits, then back to WTF (a few slots, well
; inside the half bit left before the next start bit). The next command's
; first start bit comes at least one bit time after the sample of the LF's
; stop bit.
;
; Facts relied on (TASK.md): KT55.1, KT55.2 (115200 baud, module at 115044),
; KT55.3-5 and KT55.16 (8N1, idle high, LSB first; no flow control needed:
; RTS/CTS not wired), KT55.6 and KT55.17 (AT+...= then CR LF), KT55.7
; (AT+JSDA=<3 digits>,<data>), KT55.8 (ROK CR LF at start-up), KT55.9-11
; (OK or ERR=-2 CR LF ends each command; go on either way), KT55.12 (upper
; case AT+JSDA), KT55.13-14 (unverified: any data byte, MTU >= 16; bytes are
; sent as received).

        .equ CLK_HZ, 60000000
        .equ BAUD, 115200
        .equ PER, (CLK_HZ + BAUD / 2) / BAUD            ; cycles a bit
        .equ HALF, (CLK_HZ + BAUD) / (2 * BAUD)         ; cycles in half a bit
        .equ TX, 21                                     ; uo5
        .equ RX, 11                                     ; ui3
        .assert PER < 65536, "CLK_HZ too high for a 16-bit timer period"
        .assert HALF >= 40, "CLK_HZ too low: the receive loop needs 20 slots in half a bit"

start:  set   TX                ; idle high within one slot of the start
        wt1   RX                ; RX reads 0 for the first cycles: wait for it high
        call  rxline            ; ROK CR LF

msg:    pop   r4                ; n, 1 to 16
        ldw   r5, PER
        sett  r5                ; one tick a bit, restarted
        ldi   r1, 'A'
        call  txb
        ldi   r1, 'T'
        call  txb
        ldi   r1, '+'
        call  txb
        ldi   r1, 'J'
        call  txb
        ldi   r1, 'S'
        call  txb
        ldi   r1, 'D'
        call  txb
        ldi   r1, 'A'
        call  txb
        ldi   r1, '='
        call  txb
        ldi   r1, '0'           ; hundreds: always 0
        call  txb
        mov   r6, r4            ; units
        ldi   r1, '0'           ; tens
        cmpi  r4, 10
        bcs   tens
        ldi   r1, '1'
        addi  r6, -10
tens:   call  txb
        ldi   r1, '0'
        add   r1, r6
        call  txb
        ldi   r1, ','
        call  txb
data:   pop   r1
        call  txb
        djnz  r4, data          ; bound 16
        ldi   r1, 13
        call  txb
        ldi   r1, 10
        call  txb
        call  rxline            ; OK CR LF or ERR=-2 CR LF
        bra   msg

; txb: send r1[7:0] as one 8N1 frame on TX. Uses r1, r2. The timer must tick
; once a bit. The start edge waits for the tick after next, so it is at
; least two bits after the previous frame's stop edge (11 bits start to start:
; at 12 MHz, 104 cycles a bit, 10 ticks would be 1040 cycles against
; 10 T - tol = 1039.7).
txb:    setd  1
        waitd 1                 ; 1 to 2 ticks: the stop bit lasts 2 bits
        clr   TX                ; start bit
        ldi   r2, 8
txbit:  shr   r1                ; C = next data bit
        waitd 1
        wrc   TX
        djnz  r2, txbit
        waitd 1
        set   TX                ; stop bit; the next txb waits 1 to 2 ticks more
        ret

; rxline: receive bytes on RX and push each to the outbox, up to and
; including LF. Uses r0, r2, r7 and the timer (half a bit a tick).
rxline: ldw   r7, HALF
rxb:    wtf   RX                ; start edge
        sett  r7
        ldi   r0, 0
        ldi   r2, 8
        waitd 3                 ; middle of data bit 0 (1.5 bits)
rxbit:  rdc   RX
        rcr   r0                ; LSB first: ends in r0[15:8]
        waitd 2
        djnz  r2, rxbit
        rdc   RX                ; middle of the stop bit (9.5 bits), not checked
        swap  r0
        push  r0
        cmpi  r0, 10
        bne   rxb
        ret
