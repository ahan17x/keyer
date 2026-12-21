; usb_request.s: Keyer as a USB low-speed device on endpoint 0 (T2-51).
;
; What it does. Answers the host's control transfers on endpoint 0 with the
; serializer doing the bit level (NRZI, bit stuffing, CRC-5 check, CRC-16,
; SYNC detection, EOP):
;   - SETUP + DATA0 to its own address: ACK, never NAK (KT51.14); the eight
;     setup bytes go to the outbox. SET_ADDRESS (00h 05h) keeps wValue's low
;     byte and takes it as the address only when the host has ACKed the
;     status-stage DATA1 (KT51.19, .22).
;   - IN after a request with no data stage: zero-length DATA1, then the
;     host's ACK is awaited.
;   - IN after a request with bmRequestType bit 7 = 1 (KT51.18, .20): DATA1
;     carrying the next inbox message (KT51.23), or NAK if the inbox is empty
;     (KT51.21); after the host's ACK the status stage is expected.
;   - OUT + zero-length DATA1 (status stage): ACK.
;   - A token for another address or endpoint, a keep-alive (bare EOP,
;     KT51.15), or any other packet: no answer.
; Every answer starts TA bit times on the timer grid after the frame end of
; the host packet it answers (turn-around, KT51.8, .10, .11, .12, .13).
;
; Pins. D+ = uio4, D- = uio5: the serializer's pair k = 2 (P = D+, N = D-),
; driven only by the serializer, low speed (KT51.3: J = D+ low, D- high).
; No pin instruction touches them; the pair is released (the bus's J) except
; inside a device packet. No other pin is used.
;
; Host interface (thread 0, starts at PC 0).
;   Inbox: messages, each a length byte n (1..8) then n bytes; one message is
;          sent per data-stage IN. The inbox is only tested (BFE) while a
;          token may arrive; the message bytes are popped (blocking) only
;          after the decision to send, while this device's packet is on the
;          wire, when the length byte is already there.
;   Outbox: the 8 setup bytes of every SETUP + DATA0 received, in order
;          (pushed non-blocking as they arrive; the outbox must be drained,
;          at least 8 bytes between two SETUPs).
;
; Rate and timing (KT51.1, .7, .9): one bit is BITP = CLK_HZ / 1.5 MHz cycles,
; rounded: 40 at 60 MHz (exact), 33 at 50 MHz (+1.0%). EOP SE0 is 2 bit
; times of the device's clock (80 cycles at 60 MHz, 66 at 50 MHz).
;
; Limits. Endpoint 0 only; one data packet per control read (n <= 8, so
; wLength <= 8); no retransmission of a data packet the host did not ACK
; (the message is consumed when it is sent); no STALL, no SOF, no bus reset
; handling, no remote wakeup. Setup bytes go to the outbox before their
; CRC-16 is known (a SETUP whose DATA0 is bad is pushed but not ACKed).
; Clocks: any CLK_HZ whose rounded divider is within 1.5% of 1.5 Mbit/s
; (the .assert lines); checked at 60 and 50 MHz.
;
; Facts relied on (TASK.md): KT51.1 rate, .2 SYNC, .3 J/K/SE0 levels,
; .4 NRZI, .5 bit stuffing, .6 EOP, .7 EOP width, .8 .10 .11 turn-around,
; .9 jitter, .12 18-bit-time give-up, .13 host gaps, .14 SETUP never NAKed,
; .15 keep-alive, .16 .17 PIDs and CRCs, .18 .20 control read, .19 .22
; SET_ADDRESS and the address change, .21 NAK, .23 data packet size,
; .24 token fields.

        .equ CLK_HZ, 60000000
        .equ BITP, (CLK_HZ + 750000) / 1500000   ; cycles per bit (KT51.1)
        .assert BITP * 1500000 * 1015 >= CLK_HZ * 1000, "bit rate more than 1.5% above 1.5 Mbit/s"
        .assert BITP * 1500000 * 985 <= CLK_HZ * 1000, "bit rate more than 1.5% below 1.5 Mbit/s"
        .assert BITP >= 16, "clock too slow for the turn-around budget"

        ; serializer: NRZI (1), stuffing (4), CRC-16, receiver on (0x10),
        ; PID left out of the CRC (0x20), pair k = 2 (0x80): uio4/uio5
        .equ USBCFG, 0xB5

        .equ TA, 4              ; turn-around: ticks from the host's frame end to queuing SYNC
        .equ RXTO, 120          ; bit times allowed for the host's DATA packet after its token
        .equ ACKTO, 40          ; bit times allowed for the host's ACK after our EOP
        .equ DRAINTO, 120       ; bit times allowed for the rest of a packet we ignore

        .equ PID_OUT, 0xE1
        .equ PID_IN, 0x69
        .equ PID_SETUP, 0x2D
        .equ PID_DATA0, 0xC3
        .equ PID_DATA1, 0x4B
        .equ PID_ACK, 0xD2
        .equ PID_NAK, 0x5A
        .equ SYNC, 0x80

        .equ ST_IDLE, 0         ; no control transfer in progress
        .equ ST_STATIN, 1       ; request without data stage: status IN expected
        .equ ST_DATAIN, 2       ; control read: data-stage IN expected
        .equ ST_STATOUT, 3      ; control read done: status OUT expected

; registers: r7 = device address, r6 = state, r5 = address after the
; status stage, r0-r4 scratch

start:  ldw   r0, BITP
        sett  r0                ; one tick per bit time
        ldi   r0, USBCFG
        sercfg r0
        ldi   r7, 0
        ldi   r6, ST_IDLE
        ldi   r5, 0

        bra   main

; ---- SETUP: DATA0 with 8 bytes, then ACK
tok_setup:
        setd  RXTO
        serrxt r1               ; PID
        bcs   main
        beq   main
        cmpi  r1, PID_DATA0
        bne   drain_t
        serrxt r2               ; bmRequestType
        bcs   main
        beq   main
        pushnb r2
        serrxt r3               ; bRequest
        bcs   main
        beq   main
        pushnb r3
        serrxt r4               ; wValue low
        bcs   main
        beq   main
        pushnb r4
        ldi   r0, 5             ; wValue high, wIndex, wLength
su_lp:  serrxt r1
        bcs   main
        beq   main
        pushnb r1
        djnz  r0, su_lp
        serrxt r1               ; CRC-16 bytes, then the frame end
        bcs   main
        beq   main
        serrxt r1
        bcs   main
        beq   main
        serrxt r1
        bcs   main
        bne   drain_t           ; more than 8 bytes
        setd  0                 ; turn-around reference
        andi  r1, 0x40          ; CRC-16 good
        beq   main
        waitd TA
        seri  SYNC
        seri  PID_ACK
        mov   r5, r7            ; default: the address stays
        ldi   r6, ST_DATAIN
        mov   r0, r2
        andi  r0, 0x80          ; device-to-host: a data stage follows
        bne   main
        ldi   r6, ST_STATIN
        cmpi  r2, 0x00          ; standard, device, host-to-device
        bne   main
        cmpi  r3, 0x05          ; SET_ADDRESS
        bne   main
        mov   r5, r4
        andi  r5, 0x7F
        bra   main

; ---- wait for a token: PID, two bytes, frame end
main:   serrx r1
        beq   main              ; a frame end with no byte (e.g. after a drop)
        serrx r2
        beq   main              ; a handshake: not for us
        serrx r3
        beq   main
        serrx r4
        bne   drain             ; longer than a token: a data packet, ignore it
        setd  0                 ; turn-around reference: the host's frame end
        mov   r0, r4
        andi  r0, 0x20          ; CRC-5 good
        beq   main
        swap  r4
        andi  r4, 0x03          ; no stuffing error, ended on a byte boundary
        bne   main
        cmp   r2, r7            ; ADDR = ours and ENDP bit 0 = 0
        bne   main
        andi  r3, 0x07          ; ENDP bits 3:1 = 0
        bne   main
        cmpi  r1, PID_IN
        beq   tok_in
        cmpi  r1, PID_SETUP
        beq   tok_setup
        cmpi  r1, PID_OUT
        beq   tok_out
        bra   main

; ---- IN: status stage or data stage
tok_in: cmpi  r6, ST_STATIN
        beq   in_stat
        cmpi  r6, ST_DATAIN
        bne   main              ; nothing to answer
        bfe   in_nak            ; no message: NAK
        waitd TA
        seri  SYNC
        seri  PID_DATA1
        pop   r0                ; n (the length byte is there: BFE)
in_lp:  pop   r1
        sertxc r1
        djnz  r0, in_lp
        call  wait_ack
        bne   main
        ldi   r6, ST_STATOUT
        bra   main
in_nak: waitd TA
        seri  SYNC
        seri  PID_NAK
        bra   main
in_stat:
        waitd TA
        seri  SYNC
        seri  PID_DATA1
        seri  0x00              ; CRC-16 of no bytes: ~FFFFh = 0000h
        seri  0x00
        call  wait_ack
        bne   main
        mov   r7, r5            ; SET_ADDRESS takes effect now
        ldi   r6, ST_IDLE
        bra   main

; ---- OUT: zero-length DATA1, then ACK
tok_out:
        setd  RXTO
        serrxt r1               ; PID
        bcs   main
        beq   main
        cmpi  r1, PID_DATA1
        bne   drain_t
        serrxt r1               ; CRC-16 low
        bcs   main
        beq   main
        serrxt r1               ; CRC-16 high
        bcs   main
        beq   main
        serrxt r1               ; frame end
        bcs   main
        bne   drain_t           ; data bytes: not a status stage
        setd  0                 ; turn-around reference
        andi  r1, 0x40          ; CRC-16 good
        beq   main
        waitd TA
        seri  SYNC
        seri  PID_ACK
        ldi   r6, ST_IDLE
        bra   main

; ---- the rest of a packet we do not answer
drain:  setd  DRAINTO
drain_t:
        serrxt r1
        bcs   main
        bne   drain_t           ; bound 16
        jmp   main

; ---- after our DATA1: the host's ACK. Returns Z = 1 if it came.
wait_ack:
        serwt                   ; our EOP is out
        setd  ACKTO
        serrxt r1               ; PID
        bcs   wa_no
        beq   wa_no
        serrxt r2               ; frame end
        bcs   wa_no
        bne   drain_t           ; not a handshake
        cmpi  r1, PID_ACK
        ret
wa_no:  cmpi  r6, 0xFF          ; Z = 0 (the state is never FFh)
        ret
