; usb_packet.s: Keyer as a low-speed USB function with one interrupt IN
; endpoint (address 44, endpoint 1), for T2-37 (judged by sigrok usb_packet).
;
; What it does
;   Thread 0 runs the serializer (configuration 0xB5: NRZI, bit stuffing,
;   CRC-16, receiver on, PID left out of the CRC, pair 2) with its timer as
;   the bit clock. It waits for host packets; an IN token to address 44,
;   endpoint 1 whose CRC-5 is good gets NAK when no message is held, else
;   a DATA0/DATA1 packet with exactly the held message's bytes (the engine
;   appends the CRC-16 and the EOP). The first DATA packet after reset is
;   DATA0; the PID toggles only when the host's ACK is received. Without an
;   ACK the message stays held and the next answer repeats the same PID and
;   bytes. Every other packet (IN to another address or endpoint, a token
;   with a bad CRC-5, OUT, DATA from the host, a stray handshake) is read to
;   its end and gets no answer.
;
; Pins
;   uio4 = D+ (pair P), uio5 = D- (pair N): serializer pair k = 2 [KT37.2].
;   Released (J through the bus resistors [KT37.3]) except while the engine
;   sends a packet; the engine drives J/K/SE0 and releases after the EOP's
;   J [KT37.7]. No other pin is used.
;
; Host interface
;   Inbox (thread 0): messages back to back, a length byte n (1 to 8) then
;   n bytes. A message is taken from the inbox whenever none is held, so it
;   may arrive at any time; it is kept in r0-r3 (two bytes a register) until
;   ACKed. Outbox: one byte n, pushed after the host's ACK packet has ended
;   (its SYNC and PID are on the wire), once per delivered message.
;
; Timing (all from CLK_HZ)
;   Bit time BIT = round(CLK_HZ / 1500000) cycles: 40 at 60 MHz (0%),
;   33 at 50 MHz (+1.0%) [KT37.1]; the engine places every edge on the
;   timer's tick grid, so transitions and the EOP are exact multiples of
;   BIT [KT37.9, KT37.10]; the EOP's SE0 is 2 BIT (1.333 us at 60 MHz,
;   1.320 us at 50 MHz) [KT37.11]. The answer: the receiver reports the
;   token's end at the first sample inside its SE0, the timer is restarted
;   there and SYNC is queued after GAP ticks, which puts the answer's first
;   J-to-K 4.1 bit times after the token's SE0-to-J (4.08 at 60 MHz, 4.11
;   to 4.17 at 50 MHz; inside 2 to 6.5, KT37.12). The ACK is awaited for ACK_TO bit times after the release.
;
; Limits
;   Message length 1 to 8 [KT37.20] (0 or more than 8 is not handled).
;   One endpoint, IN only; no SETUP/control transfers, no bus reset or
;   suspend handling. CLK_HZ must give BIT within 1.5% (asserted).
;
; TASK.md facts relied on: KT37.1 (rate, tolerance), KT37.2 (J/K/SE0),
;   KT37.3 (pull-up: idle J), KT37.4 (SYNC), KT37.5 (NRZI), KT37.6 and
;   KT37.8 (stuffing), KT37.7 (EOP), KT37.9 to KT37.11 (edge and EOP
;   timing), KT37.12 (2 to 6.5 bit turnaround), KT37.13 (host waits 18
;   bit times), KT37.14 (LSB first), KT37.15 to KT37.18 (PIDs, token,
;   data and handshake formats, CRC-5 and CRC-16), KT37.16 and KT37.21 to
;   KT37.23 (NAK, DATA0/DATA1 toggling, retry), KT37.20 (0 to 8 bytes).
;
; Registers: r0-r3 message bytes (b0 | b1 << 8, ...), r4 message length
; (0: none held), r5 the DATA PID to send next (0xC3 or 0x4B), r6 r7 temps.

        .equ  CLK_HZ, 60000000
        .equ  BIT, (CLK_HZ + 750000) / 1500000       ; cycles per bit, rounded
        .assert (BIT * 1500000 - CLK_HZ) * 1000 <= 15 * CLK_HZ, "bit time more than 1.5% short"
        .assert (CLK_HZ - BIT * 1500000) * 1000 <= 15 * CLK_HZ, "bit time more than 1.5% long"
        .equ  SERCONF, 0xB5     ; NRZI, stuffing, CRC-16, rx on, skip PID, pair 2
        .equ  GAP, 3            ; ticks from the timer restart to queueing SYNC
        .equ  ACK_TO, 26        ; bit times to wait for the ACK's PID
        .equ  PID_IN, 0x69
        .equ  PID_ACK, 0xD2
        .equ  PID_NAK, 0x5A
        .equ  PID_DATA0, 0xC3
        .equ  DTOGGLE, 0xC3 ^ 0x4B
        .equ  ADDR_EP0, 44 | (1 << 7)   ; first token byte: ADDR, ENDP[0]
        .equ  ST_TOKEN, 0x03A0  ; status: overrun, stuff error, frame error, CRC-5 good
        .equ  ST_ERR, 0x0380    ; status: overrun, stuff error, frame error

start:  ldw   r6, BIT
        sett  r6                ; the bit clock
        ldi   r6, SERCONF
        sercfg r6
        ldi   r4, 0             ; no message held
        ldi   r5, PID_DATA0     ; first DATA packet is DATA0

; ---- idle: take a message when none is held, wait for a host packet
idle:   cmpi  r4, 0
        bne   wt
        popnb r4                ; C = 1: a length byte
        bcc   wt
        mov   r7, r4            ; load n bytes into r0-r3
        pop   r0
        dec   r7
        beq   wt
        pop   r6
        swap  r6
        or    r0, r6
        dec   r7
        beq   wt
        pop   r1
        dec   r7
        beq   wt
        pop   r6
        swap  r6
        or    r1, r6
        dec   r7
        beq   wt
        pop   r2
        dec   r7
        beq   wt
        pop   r6
        swap  r6
        or    r2, r6
        dec   r7
        beq   wt
        pop   r3
        dec   r7
        beq   wt
        pop   r6
        swap  r6
        or    r3, r6
wt:     setd  2
        serrxt r6               ; PID (the engine consumed SYNC)
        bcs   idle              ; nothing yet: look at the inbox again
        beq   idle              ; a frame end with no byte
        cmpi  r6, PID_IN
        bne   skip
        serrx r6                ; ADDR | ENDP[0] << 7
        beq   idle
        serrx r7                ; ENDP[3:1] | CRC5 << 3
        beq   idle
        cmpi  r6, ADDR_EP0
        bne   skip
        andi  r7, 7
        bne   skip
        serrx r6                ; the frame end and its status
        bne   skip              ; more than two bytes: not a token
        ldw   r7, ST_TOKEN
        and   r6, r7
        cmpi  r6, 0x20          ; CRC-5 good, no error
        bne   idle

; ---- answer: the token ended in this bit time
        ldw   r7, BIT
        sett  r7                ; restart the bit clock at the token's end
        waitd GAP
        seri  0x80              ; SYNC
        cmpi  r4, 0
        beq   nak
        sertx r5                ; DATA0 / DATA1
        mov   r7, r4
        mov   r6, r0
        sertxc r6
        dec   r7
        beq   sent
        swap  r6
        sertxc r6
        dec   r7
        beq   sent
        mov   r6, r1
        sertxc r6
        dec   r7
        beq   sent
        swap  r6
        sertxc r6
        dec   r7
        beq   sent
        mov   r6, r2
        sertxc r6
        dec   r7
        beq   sent
        swap  r6
        sertxc r6
        dec   r7
        beq   sent
        mov   r6, r3
        sertxc r6
        dec   r7
        beq   sent
        swap  r6
        sertxc r6
sent:   serwt                   ; CRC-16, EOP and release are the engine's
        setd  ACK_TO
        serrxt r6               ; the handshake's PID
        bcs   idle              ; no ACK: keep the message, same PID
        beq   idle
        cmpi  r6, PID_ACK
        bne   skip
        serrx r6                ; its frame end
        bne   skip
        ldw   r7, ST_ERR
        and   r6, r7
        bne   idle
        push  r4                ; delivered: its length to the host
        xori  r5, DTOGGLE
        ldi   r4, 0
        jmp   idle

nak:    seri  PID_NAK
        jmp   idle

; ---- read the rest of a packet that gets no answer
skip:   serrx r6
        bne   skip
        jmp   idle
