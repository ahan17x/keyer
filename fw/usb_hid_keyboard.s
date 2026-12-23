; usb_hid_keyboard.s: a USB low-speed (1.5 Mbit/s) HID boot keyboard, tile 0 of keyer-s1 (512 words).
;
; What it does. Thread 0 is the device side of the bus; the serializer does SYNC, NRZI, bit
; stuffing, CRC-5/CRC-16 checks, CRC-16 generation and EOP. It answers bus reset (address 0),
; SETUP/IN/OUT tokens to its address with a good CRC-5 (KH.31: nothing else is answered),
; control transfers on endpoint 0 (KH.29: ACK every good SETUP DATA0, data stage DATA1,
; DATA0, ... of 8 bytes, at most wLength in all, status stage a zero-length DATA1 the other
; way) for GET_DESCRIPTOR device (18), configuration (34) and HID report (63),
; SET_ADDRESS (in effect after its status stage, KH.11), SET_CONFIGURATION (EP1 back to
; DATA0, KH.32), SET_IDLE, GET_PROTOCOL / SET_PROTOCOL (report protocol after reset,
; KH.17, KH.14, KH.25), SET_REPORT (the one LED byte to the outbox, KH.15) and GET_REPORT
; (the last report endpoint 1 delivered, zeros before any, KH.14); any other request
; (DEVICE_QUALIFIER, KH.30, strings, ...) STALLs its data and status stages. Endpoint 1
; (interrupt IN) NAKs while no event is queued (KH.16) and otherwise sends the boot report
; modifiers 00 keycode 00 00 00 00 00 (KH.18), the PID flipping only on the host's ACK and
; an unACKed report repeated unchanged (KH.32).
;
; Pins. D+ = uio4, D- = uio5: serializer pair 2 (SERCFG bits 7:6 = 2). Driven only by the
; serializer for this device's own packets (K first, EOP = SE0 2 bits, J 1 bit, released;
; KH.7, KH.3); no other pin is written, no uo pin is used. Thread 1 is not used.
;
; Host interface (thread 0). Inbox: events [modifiers, keycode], one boot report each, in
; order, at any time (also before enumeration); the inbox itself is the queue (16 bytes = 8
; events not yet taken). A keycode byte that arrives later than its modifiers is waited for
; (the poll is NAKed meanwhile). Outbox: one byte per SET_REPORT(Output), the LED bits.
;
; Timing, all from CLK_HZ: bit period BITP = round(CLK_HZ / 1.5 MHz), 40 cycles at 60 MHz,
; 33 at 50 MHz (+1.01 %, within KH.1's 1.5 %; asserted for any CLK_HZ). The timer ticks once
; per bit; SETD GAP at each received frame end and a BDR poll before SYNC put the first K
; GAP + 1 to GAP + 2 ticks after the end of the host's EOP SE0 is seen, which is 3.7 to 4.7
; bit times after its SE0-to-J (KH.4: 2 to 6.5 here). An SE0 longer than 2 us (RSTC
; cycles) is a bus reset (KH.6: over 2.5 us; an EOP or a keep-alive, 1.33 us, is not).
; There is no WAITD: --check-timing has nothing to report, and the reply time was measured
; on the model (work/test_usb.py).
;
; Limits. One control transfer at a time; wLength above 255 counts as 255. An OUT data stage
; is 0 or 1 byte (SET_REPORT); a longer one is not answered. wIndex, report IDs and the
; toggle of received DATA packets are not checked. SET_IDLE is accepted with no idle
; timer: reports go on a change only (KH.16, KH.25). At most 8 events wait in the inbox.
; CLK_HZ must give BITP within 1.5 % and RSTC below 256 cycles (clocks up to 127 MHz).
;
; Registers: r7 = flags (low byte) and address (high byte); r6 = EP0 stage, 0x100 + bytes
; left in an IN data stage; r5 = where the EP0 data stage's next packet starts (or the new
; address); r4 = the last report delivered; r3 = the report being sent; r2 = the start of the
; packet after the one awaiting its ACK; r0, r1 scratch.
;
; TASK.md facts relied on: KH.1 KH.2 KH.3 KH.4 KH.5 KH.6 KH.7 KH.8 KH.9 KH.10 KH.11 KH.12
; KH.13 KH.14 KH.15 KH.16 KH.17 KH.18 KH.19 KH.20 KH.21 KH.22 KH.23 KH.24 KH.25 KH.26 KH.28
; KH.29 KH.30 KH.31 KH.32 KH.33 KH.34 KH.35 E.6 (KH.29 to KH.35 and USB 2.0 itself are
; unverified, as TASK.md says). Descriptors are TASK.md's bytes (VID 0x1209 PID 0x0001,
; pid.codes' test PID, for private testing only, KH.13).

        .equ  CLK_HZ, 60000000
        .equ  BITP, (CLK_HZ + 750000) / 1500000   ; cycles per bit, rounded (40 at 60 MHz, 33 at 50 MHz)
        .equ  RSTC, CLK_HZ / 500000               ; 2 us in cycles: an SE0 longer than this is a bus reset
        .equ  GAP, 4                              ; reply deadline in bit ticks after the frame end
        .equ  DP, 4                               ; uio4 = D+
        .equ  DM, 5                               ; uio5 = D-
        .equ  SERC, 0xB5                          ; pair 2, PID out of CRC, rx on, CRC-16, stuffing, NRZI
        .assert BITP * 1500000 * 1000 <= CLK_HZ * 1015, "bit rate more than 1.5 % slow"
        .assert BITP * 1500000 * 1000 >= CLK_HZ * 985, "bit rate more than 1.5 % fast"
        .assert RSTC > 2 * BITP + 8, "reset threshold not above a 2-bit SE0"
        .assert RSTC * 400000 < CLK_HZ, "reset threshold not below 2.5 us"
        .assert RSTC < 256, "reset threshold does not fit CMPI"

        ; r7 low byte: flags; r7 high byte: the device address
        .equ  F_PROTO, 0x01                       ; 1 = report protocol, 0 = boot
        .equ  F_TGL1, 0x02                        ; EP1: next report is DATA1
        .equ  F_PEND, 0x04                        ; EP1: r3 holds a report not yet ACKed
        .equ  F_PART, 0x08                        ; EP1: r3 low byte holds an event's modifiers, keycode not popped
        .equ  F_TGL0, 0x10                        ; EP0 data stage: next packet is DATA0
        .equ  X_MASK, 0xE0                        ; what the next packet may be:
        .equ  X_ACK0, 0x20                        ;   the host's ACK of our EP0 data
        .equ  X_ACK1, 0x40                        ;   the host's ACK of our EP1 report
        .equ  X_SETUP, 0x60                       ;   the DATA0 of a SETUP to us
        .equ  X_OUT0, 0x80                        ;   the DATA of an OUT to our EP0
        ; r6: EP0 stage; in the IN data stage r6 = 0x100 + the bytes left (packets from r5)
        .equ  S_IDLE, 0
        .equ  S_SIN, 2                            ; IN status stage (zero-length DATA1)
        .equ  S_SADDR, 3                          ; IN status stage of SET_ADDRESS (new address in r5)
        .equ  S_DOUT, 4                           ; OUT data stage of SET_REPORT
        .equ  S_STALL, 5                          ; STALL until the next SETUP

        .org  0
start:  ldi   r0, BITP
        sett  r0                                  ; the timer is the serializer's bit clock
        ldi   r0, SERC
        sercfg r0
        ldi   r7, F_PROTO                         ; address 0, report protocol; r3 = r4 = r6 = 0
        jmp   idle
; ---------------------------------------------------------------- EP0 data: pairs in r1, CALL send2
d_getrep:                                         ; GET_REPORT: the last report EP1 delivered
        mov   r1, r4
        andi  r1, 0xFF
        call  send2
        mov   r1, r4
        swap  r1
        andi  r1, 0xFF
        call  send2
        ldi   r1, 0
        call  send2
        call  send2
        jmp   cdone
d_proto:                                          ; GET_PROTOCOL
        mov   r1, r7
        andi  r1, F_PROTO
        call  send2
        jmp   cdone

; d_dev: 18 bytes
d_dev:
        ldw   r1, 0x0112
        call  send2           ; 12 01
        ldw   r1, 0x0200
        call  send2           ; 00 02
        ldi   r1, 0x00        
        call  send2           ; 00 00
        ldih  r1, 0x08
        call  send2           ; 00 08
        ldw   r1, 0x1209
        call  send2           ; 09 12
        ldi   r1, 0x01        
        call  send2           ; 01 00
        call  send2           ; 00 01 (r1 already holds it)
        ldi   r1, 0x00        
        call  send2           ; 00 00
        ldw   r1, 0x0100
        call  send2           ; 00 01
        jmp   cdone

; d_cfg: 34 bytes
d_cfg:
        ldw   r1, 0x0209
        call  send2           ; 09 02
        ldi   r1, 0x22        
        call  send2           ; 22 00
        ldw   r1, 0x0101
        call  send2           ; 01 01
        ldw   r1, 0x8000
        call  send2           ; 00 80
        ldw   r1, 0x0932
        call  send2           ; 32 09
        ldi   r1, 0x04        
        call  send2           ; 04 00
        ldih  r1, 0x01
        call  send2           ; 00 01
        ldw   r1, 0x0103
        call  send2           ; 03 01
        ldi   r1, 0x01        
        call  send2           ; 01 00
        ldw   r1, 0x2109
        call  send2           ; 09 21
        ldw   r1, 0x0111
        call  send2           ; 11 01
        ldw   r1, 0x0100
        call  send2           ; 00 01
        ldw   r1, 0x3F22
        call  send2           ; 22 3F
        ldw   r1, 0x0700
        call  send2           ; 00 07
        ldw   r1, 0x8105
        call  send2           ; 05 81
        ldw   r1, 0x0803
        call  send2           ; 03 08
        ldw   r1, 0x0A00
        call  send2           ; 00 0A
        jmp   cdone

; d_rep: 63 bytes
d_rep:
        ldw   r1, 0x0105
        call  send2           ; 05 01
        ldw   r1, 0x0609
        call  send2           ; 09 06
        ldw   r1, 0x01A1
        call  send2           ; A1 01
        ldw   r1, 0x0705
        call  send2           ; 05 07
        ldw   r1, 0xE019
        call  send2           ; 19 E0
        ldw   r1, 0xE729
        call  send2           ; 29 E7
        ldi   r1, 0x15        
        call  send2           ; 15 00
        ldw   r1, 0x0125
        call  send2           ; 25 01
        ldw   r1, 0x0175
        call  send2           ; 75 01
        ldw   r1, 0x0895
        call  send2           ; 95 08
        ldw   r1, 0x0281
        call  send2           ; 81 02
        ldw   r1, 0x0195
        call  send2           ; 95 01
        ldw   r1, 0x0875
        call  send2           ; 75 08
        ldw   r1, 0x0181
        call  send2           ; 81 01
        ldw   r1, 0x0595
        call  send2           ; 95 05
        ldw   r1, 0x0175
        call  send2           ; 75 01
        ldw   r1, 0x0805
        call  send2           ; 05 08
        ldw   r1, 0x0119
        call  send2           ; 19 01
        ldw   r1, 0x0529
        call  send2           ; 29 05
        ldw   r1, 0x0291
        call  send2           ; 91 02
        ldw   r1, 0x0195
        call  send2           ; 95 01
        ldw   r1, 0x0375
        call  send2           ; 75 03
        ldw   r1, 0x0191
        call  send2           ; 91 01
        ldw   r1, 0x0695
        call  send2           ; 95 06
        ldw   r1, 0x0875
        call  send2           ; 75 08
        ldi   r1, 0x15        
        call  send2           ; 15 00
        ldw   r1, 0x6525
        call  send2           ; 25 65
        ldw   r1, 0x0705
        call  send2           ; 05 07
        ldi   r1, 0x19        
        call  send2           ; 19 00
        ldw   r1, 0x6529
        call  send2           ; 29 65
        ldi   r1, 0x81        
        call  send2           ; 81 00
        ldi   r1, 0xC0        
        call  send2           ; C0
        jmp   cdone


; ---------------------------------------------------------------- idle: a packet or a bus reset
idle:   serst r0
        andi  r0, 0x14                            ; a received byte or a frame end
        bne   pkt
        bp1   DM, idle                            ; J
        bp1   DP, idle                            ; K
        rdcyc r1                                  ; SE0: how long?
se0:    bp1   DM, idle                            ; over: an EOP or a keep-alive
        rdcyc r0
        sub   r0, r1
        cmpi  r0, RSTC
        bcs   se0
        andi  r7, F_PEND | F_PART                 ; bus reset: address 0, EP0 idle, queued report kept
        ori   r7, F_PROTO
        ldi   r6, 0
rstw:   bp0   DM, rstw                            ; until J
        ldi   r0, SERC
        sercfg r0                                 ; forget what the receiver made of the reset
        bra   idle

; ---------------------------------------------------------------- a packet: r0 = PID
pkt:    serrx r0
        beq   idle                                ; a frame end without a byte
        mov   r1, r7
        andi  r1, X_MASK                          ; r1 = what this packet may be
        ori   r7, X_MASK
        xori  r7, X_MASK                          ; only this packet may use it
        cmpi  r0, 0x69
        beq   p_tok                               ; IN
        cmpi  r0, 0xE1
        beq   p_tok                               ; OUT
        cmpi  r0, 0x2D
        beq   p_tok                               ; SETUP
        cmpi  r0, 0xD2
        beq   p_ack                               ; ACK
        cmpi  r0, 0xC3
        beq   p_dat                               ; DATA0
        cmpi  r0, 0x4B
        beq   p_dat                               ; DATA1
drain:  serrx r0                                  ; anything else: to its end, no answer
        bne   drain
        bra   idle
p_dat:  jmp   p_data

; ---------------------------------------------------------------- handshakes and packet starts
nak:    ldi   r0, 0x5A
        bra   hs
stall:  ldi   r0, 0x1E
        bra   hs
ack:    ldi   r0, 0xD2
hs:     call  txstart
        bra   idle

; wait for the reply deadline (SETD GAP at the frame end), then SYNC and the PID in r0
txstart:
        bdr   txs1
        bra   txstart
txs1:   seri  0x80
        sertx r0
        ret

; send r1's low byte, then its high byte, counting r0 down; at 0 the packet is complete
send2:  sertxc r1
        djnz  r0, s2b
cdone:  rdlr  r2                                  ; where the next packet of the stage starts
        ori   r7, X_ACK0
        bra   idle
s2b:    swap  r1
        sertxc r1
        djnz  r0, s2c
        bra   cdone
s2c:    ret

; ---------------------------------------------------------------- token: two bytes, then the frame end
p_tok:  serrx r1
        beq   idle
        serrx r2
        beq   idle
        andi  r2, 7
        swap  r2
        or    r1, r2                              ; r1 = address | endpoint << 7
        serrx r2
        bne   drain
        setd  GAP                                 ; a reply starts GAP ticks from here
        andi  r2, 0x20                            ; CRC-5 good?
        beq   idle
        mov   r2, r7
        swap  r2
        andi  r2, 0x7F                            ; our address
        cmp   r1, r2
        beq   tok0
        ori   r2, 0x80
        cmp   r1, r2
        bne   idle                                ; not for us
        cmpi  r0, 0x69                            ; endpoint 1: IN only
        beq   in1
        bra   idle
tok0:   cmpi  r0, 0x69
        beq   in0
        ori   r7, X_OUT0
        cmpi  r0, 0xE1
        beq   idle
        xori  r7, X_OUT0 ^ X_SETUP
        bra   idle

; ---------------------------------------------------------------- IN to endpoint 0
in0:    cmpi  r6, 0xFF
        bcc   in0d                                ; data stage
        cmpi  r6, S_SIN
        beq   in0z
        cmpi  r6, S_SADDR
        beq   in0z
        cmpi  r6, S_STALL
        beq   stall
        bra   nak
in0z:   ldi   r0, 0x4B                            ; status stage: zero-length DATA1
        call  txstart
zlp:    seri  0                                   ; the CRC-16 of nothing
        seri  0
        ori   r7, X_ACK0
        bra   idle
in0d:   mov   r2, r6
        andi  r2, 0xFF                            ; bytes left
        cmpi  r2, 8
        bcs   in0c
        ldi   r2, 8
in0c:   ldi   r0, 0x4B
        mov   r1, r7
        andi  r1, F_TGL0
        beq   in0p
        ldi   r0, 0xC3
in0p:   call  txstart
        mov   r0, r2
        beq   zlp
        jmpr  r5                                  ; timing: r0 bytes from r5 on, ends at cdone; r5 is a d_* table start or the return after a call send2 in those tables (cdone's RDLR); this program has no WAITD (tools/test_jmpr_waivers.py)

; ---------------------------------------------------------------- IN to endpoint 1: the boot report
in1:    mov   r0, r7
        andi  r0, F_PEND
        bne   in1s                                ; not ACKed yet: the same again
        mov   r0, r7
        andi  r0, F_PART
        bne   in1k
        popnb r0                                  ; modifiers
        bcc   nak
        mov   r3, r0
        ori   r7, F_PART
in1k:   popnb r0                                  ; keycode
        bcc   nak
        swap  r0
        or    r3, r0
        xori  r7, F_PART | F_PEND
in1s:   ldi   r0, 0xC3
        mov   r1, r7
        andi  r1, F_TGL1
        beq   in1p
        ldi   r0, 0x4B
in1p:   call  txstart
        sertxc r3                                 ; modifiers
        seric 0
        mov   r0, r3
        swap  r0
        sertxc r0                                 ; keycode
        seric 0
        seric 0
        seric 0
        seric 0
        seric 0
        ori   r7, X_ACK1
        jmp   idle

; ---------------------------------------------------------------- the host's ACK of what we sent last
p_ack:  serrx r0
        bne   drain3
        cmpi  r1, X_ACK1
        beq   ack1
        cmpi  r1, X_ACK0
        bne   idle3
        cmpi  r6, 0xFF
        bcs   ack0s
        mov   r5, r2                              ; data stage: the next packet starts after this one
        xori  r7, F_TGL0
        mov   r0, r6
        andi  r0, 0xFF
        cmpi  r0, 8
        bcc   ack0f
        sub   r6, r0                              ; fewer than 8 were left: none now
        bra   idle3
ack0f:  addi  r6, -8
        bra   idle3
ack0s:  cmpi  r6, S_SADDR
        bne   ack0i
        andi  r7, 0xFF                            ; SET_ADDRESS's status stage is done: new address
        mov   r0, r5
        swap  r0
        or    r7, r0
ack0i:  ldi   r6, 0                               ; status stage done
        bra   idle3
ack1:   xori  r7, F_TGL1 | F_PEND                 ; report delivered
        mov   r4, r3
idle3:  jmp   idle
drain3: jmp   drain
ack3:   jmp   ack
stall3: jmp   stall

; ---------------------------------------------------------------- DATA after our SETUP token or an OUT to EP0
p_data: cmpi  r1, X_SETUP
        beq   sdata
        cmpi  r1, X_OUT0
        bne   drain3
        ldi   r2, 0                               ; r2 = 0: zero-length
        serrx r1                                  ; the data byte, or the CRC
        beq   idle3
        serrx r0
        beq   idle3
        serrx r0
        beq   od1                                 ; CRC only: zero-length
        ldi   r2, 1
        serrx r0
        bne   drain3                              ; more than one byte: no answer
od1:    setd  GAP
        andi  r0, 0x40                            ; CRC-16 good?
        beq   idle3
        cmpi  r6, S_STALL
        beq   stall3
        cmpi  r6, 0xFF
        bcc   od_din                              ; status stage of a control read: done
        cmpi  r6, S_DOUT
        bne   ack3                                ; a repeat (our ACK was lost): ACK only
        cmpi  r2, 0
        beq   ack3
        pushnb r1                                 ; SET_REPORT: the LED byte to the outbox
        ldi   r6, S_SIN
        bra   ack3
od_din: ldi   r6, S_IDLE
        bra   ack3

; SETUP data: r1 = bRequest | request type, r5 wValue, r2 wLength (255 if larger)
rxb:    serrx r0                                  ; a byte, or give up on a short packet
        beq   idle3
        ret
sdata:  ldi   r6, S_IDLE                          ; r5 changes below: no data stage from it
        cmpi  r0, 0xC3
        bne   drain3
        call  rxb                                 ; bmRequestType
        andi  r0, 0x60
        mov   r1, r0
        call  rxb                                 ; bRequest
        or    r1, r0
        call  rxb                                 ; wValue
        mov   r5, r0
        call  rxb
        swap  r0
        or    r5, r0
        call  rxb                                 ; wIndex
        call  rxb
        call  rxb                                 ; wLength
        mov   r2, r0
        call  rxb
        cmpi  r0, 0
        beq   sd1
        ldi   r2, 0xFF
sd1:    call  rxb                                 ; CRC-16
        call  rxb
        serrx r0
        bne   drain4
        setd  GAP
        andi  r0, 0x40                            ; CRC-16 good?
        beq   idle4                               ; no handshake: the host repeats it
        ldi   r0, 0xD2
        call  txstart                             ; ACK, and decode while it goes out
        ori   r7, F_TGL0
        xori  r7, F_TGL0                          ; a data stage starts with DATA1
        cmpi  r1, 0x06
        beq   getdesc
        cmpi  r1, 0x05
        beq   setaddr
        cmpi  r1, 0x09
        beq   setconf
        cmpi  r1, 0x2A
        beq   st_sin                              ; SET_IDLE: reports go on a change only anyway
        cmpi  r1, 0x2B
        beq   setproto
        cmpi  r1, 0x29
        beq   setrep
        cmpi  r1, 0x23
        beq   getproto
        cmpi  r1, 0x21
        beq   getrep
st_stall:
        ldi   r6, S_STALL
        bra   idle4
idle4:  jmp   idle
drain4: jmp   drain
getdesc:
        swap  r5                                  ; index << 8 | type
        cmpi  r5, 1
        beq   gd_dev
        cmpi  r5, 2
        beq   gd_cfg
        cmpi  r5, 0x22
        bne   st_stall
        ldi   r0, 63
        ldi   r5, d_rep
        bra   din
gd_dev: ldi   r0, 18
        ldi   r5, d_dev
        bra   din
gd_cfg: ldi   r0, 34
        ldi   r5, d_cfg
        bra   din
getrep: ldi   r0, 8
        ldi   r5, d_getrep
        bra   din
getproto:
        ldi   r0, 1
        ldi   r5, d_proto
din:    cmp   r2, r0                              ; min(wLength, length)
        bcs   din1
        mov   r2, r0
din1:   mov   r6, r2
        ldih  r6, 1                               ; data stage
        bra   idle4
setaddr:
        andi  r5, 0x7F
        ldi   r6, S_SADDR
        bra   idle4
setconf:
        ori   r7, F_TGL1
        xori  r7, F_TGL1                          ; EP1's next report is DATA0
        bra   st_sin
setproto:
        ori   r7, F_PROTO
        xori  r7, F_PROTO
        andi  r5, 1
        or    r7, r5
st_sin: ldi   r6, S_SIN
        bra   idle4
setrep: ldi   r6, S_DOUT
        bra   idle4

