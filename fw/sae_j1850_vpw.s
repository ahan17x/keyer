; sae_j1850_vpw.s: SAE J1850 VPW transmitter, 1x rate (10.4 kbit/s), thread 0.
;
; What it does: takes messages from the inbox and sends each as one VPW
; frame on uo5: SOF (active 200 us), then the message bytes and a CRC-8
; byte, MSB first, one symbol per bit, symbols alternating passive/active
; starting passive (logic 0 = passive 64 us / active 128 us, logic 1 =
; passive 128 us / active 64 us), then the line stays passive (EOF, IFS).
; The CRC-8 (poly 0x1D, init 0xFF, MSB first, one's complement sent) is
; computed in firmware: 00 FF 55 11 -> B8, "123456789" -> 4B.
;
; Pins: uo5 (pin 21) = VPW data at logic level, high = active, low =
; passive (idle). It is written 0 first (it is 0 from reset anyway); no
; other pin is touched.
;
; Host interface (thread 0): inbox = per message a length byte n (4..11)
; then the n bytes; the thread waits for the next length with a blocking
; POP, forever. After each frame's last bit (its final falling edge) the
; CRC byte that was sent is pushed to the outbox.
;
; Timing: a 4 us timer tick (CLK_HZ / 250000 cycles); every edge is the
; instruction right after a WAITD, so all edges sit on the tick grid at
; the same offset: symbols are exactly 64, 128 and 200 us. The first SOF
; rises 304 us after the thread starts; each later SOF 304 us after the
; previous frame's last edge (IFS 300 us + 1 tick; if the next message
; arrives later than that, the SOF rises 0 to 1 tick after it arrives, on
; the grid). The bytes of a message must already be in the inbox when its
; frame needs them (a POP mid-frame would stretch a symbol).
;
; Limits: n = 4..11 message bytes (12 with the CRC, K42.7); the firmware
; itself accepts n = 1..255 but does not check it. CLK_HZ must be a
; multiple of 250 kHz and at least 4 MHz (60, 50 and 4 MHz tested).
;
; TASK.md facts relied on: K42.1-K42.6 (SOF 200 us, symbol widths 64/128
; us, alternation, MSB first, EOF 280 us, IFS 300 us, +-2 us tolerance),
; K42.7 (12 bytes max), K42.8 (CRC-8 definition and check values),
; K42.9 (1x rate), K42.10 (high = active), K42.11 (sigrok decoder windows).
;
; Registers: r1 shift register (byte in bits 15:8), r2 symbol pairs left
; in the byte, r3 CRC bit count, r4 CRC register (bits 15:8), r5 bytes
; left, r6 polynomial 0x1D00, r7 tick period, r0 scratch.

        .equ  CLK_HZ, 60000000
        .equ  TICK, CLK_HZ / 250000             ; cycles per 4 us tick
        .assert CLK_HZ % 250000 == 0, "CLK_HZ must be a multiple of 250 kHz (4 us ticks)"
        .assert TICK >= 16, "CLK_HZ below 4 MHz: too few slots per symbol"
        .assert TICK <= 65535, "CLK_HZ too high for a 16-bit timer period"
        .equ  T_SHORT, 16                       ; 64 us
        .equ  T_SOF, 50                         ; 200 us
        .equ  T_IFS, 75                         ; 300 us

start:  clr   uo5                               ; first write to uo5 is a 0
        ldw   r7, TICK
        sett  r7                                ; idle time counts from here
        ldw   r6, 0x1D00                        ; x^8+x^4+x^3+x^2+1, in bits 15:8

frame:  pop   r5                                ; n, the message length
        waitd T_IFS                             ; timing: waits for the host's next message; IFS from the last edge
        setd  0                                 ; if the message came late, re-anchor here
        waitd 1                                 ; and start on a tick
        set   uo5                               ; SOF rises
        ldw   r4, 0xFF00                        ; CRC register = 0xFF
        call  getbyte
        waitd T_SOF - T_SHORT                   ; timing: the message bytes are already in the inbox
pair:   waitd T_SHORT                           ; timing: the message bytes are already in the inbox
        clr   uo5                               ; passive symbol
        shl   r1                                ; C = bit
        bcc   p_s
        waitd T_SHORT                           ; logic 1: passive 128 us
p_s:    waitd T_SHORT
        set   uo5                               ; active symbol
        shl   r1
        bcs   a_s
        waitd T_SHORT                           ; logic 0: active 128 us
a_s:    djnz  r2, pair
        dec   r5                                ; byte done
        bcs   done                              ; it was the CRC byte
        beq   crcb                              ; the last message byte: the CRC next
        call  getbyte
        bra   pair
crcb:   mov   r1, r4
        not   r1                                ; one's complement of the CRC
        ldi   r2, 4
        bra   pair
done:   waitd T_SHORT
        clr   uo5                               ; the frame's last edge (EOF begins)
        mov   r0, r4
        not   r0
        swap  r0
        push  r0                                ; the CRC byte sent
        bra   frame

; getbyte: r1 = next message byte << 8, CRC updated with it, r2 = 4 pairs.
getbyte:
        pop   r1
        swap  r1
        xor   r4, r1
        ldi   r3, 8
gb1:    shl   r4
        bcc   gb2
        xor   r4, r6
gb2:    djnz  r3, gb1
        ldi   r2, 4
        ret
