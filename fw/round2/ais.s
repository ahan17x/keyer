; ais.s: an AIS base station's data link on one VHF channel (ITU-R M.1371-5
; Annex 2) for Keyer, one tile, thread 0 only (thread 1 is not used).
;
; What it does
;   Receives every burst on RXD (NRZI, bit stuffing, FCS), hands it to the
;   host, answers Message 6 / 12 to its own MMSI with Message 7 / 13, and
;   sends the host's messages. One burst per rising edge of SLOT: the
;   acknowledgement if one waits, else the next host message, else nothing.
;
; Pins    ui3 (11) RXD in     NRZI from the demodulator
;         ui4 (12) SLOT in    rising edge = start of an own slot
;         uo5 (21) TXD out    NRZI to the modulator
;         uo6 (22) PTT out    1 = RF power on
;
; Host interface (thread 0; load at 0, start with PC0 = 0)
;   inbox   L (7..126), then L data octets, sent unchanged; messages queue.
;   outbox  records: octets as received, the two FCS octets included, 10 sent
;           as 10 10, then 10 03 (good) or 10 04 (throw the record away).
;           Octets come as they are received; the host must keep the 16-byte
;           outbox from filling up (1 octet per 0.83 ms).
;
; Limits  Clocks: 60 MHz, 50 MHz, 2.4 MHz (others: the .asserts decide).
;         A frame outside 7..126 data octets ends in 10 04, whatever its FCS.
;         One acknowledgement can wait; a further Message 6 / 12 that comes
;         before it is sent goes to the host but is not acknowledged.
;         A length byte outside 7..126 is not checked (0 sends an empty burst).
;
; TASK.md facts relied on: KR32.1 (9600 bit/s), 32.2 (NRZI), 32.3 to 32.8
;   (burst, stuffing, FCS), 32.9 (up to five slots), 32.10, 32.12 (start
;   times), 32.11 (power off), 32.13 (octet and bit order), 32.14 (bad FCS),
;   32.15 (seven 1s), 32.16 (126 octets), 32.17 to 32.20 (Messages 6, 7, 12, 13).

.equ CLK_HZ, 60000000
.equ MMSI, 2320001

.equ RXD, ui3
.equ SLOT, ui4
.equ TXD, uo5
.equ PTT, uo6

; Receive timer: 25 ticks a bit. The time limit in r1 is T0 (1.5 bits after an
; edge) plus one bit for every 1 since, so r1 also counts the 1s.
.equ RXP, CLK_HZ / 240000
.equ TB, 25
.equ T0, 37
.equ T5, T0 + 5 * TB
.equ T6, T0 + 6 * TB
.equ T7, T0 + 7 * TB            ; seven or more 1s: idle or broken off
.assert (RXP * 240000 * 200 >= CLK_HZ * 199), "receive timer more than 0.5 % off"

; Transmit timer: three bits are 3 K + KX ticks of TXP cycles exactly (at
; 50 MHz 625 ticks of 25 cycles, sent as 208, 208, 209).
.equ TXP, 1 + 24 * (CLK_HZ >= 40000000)
.equ T3B, CLK_HZ / 3200 / TXP
.equ K, T3B / 3
.equ KX, T3B - 3 * K
.equ LEAD, K / 8                ; taken off the first wait: the mean time to see SLOT
.assert (T3B * TXP * 3200 == CLK_HZ), "three bits are not a whole number of transmit ticks"
.assert (K + KX <= 255), "a bit does not fit one WAITD"
.assert (K >= 100), "transmit ticks too coarse"

; The own MMSI as octets 5 to 8 of a message (30 bits, then two others)
.equ M0, (MMSI >> 22) & 0xFF
.equ M1, (MMSI >> 14) & 0xFF
.equ M2, (MMSI >> 6) & 0xFF
.equ M3, (MMSI << 2) & 0xFC

; r6, receiving
.equ LEVEL, 0x01                ; RXD as last seen (sending: TXD)
.equ SP, 0x02                   ; SLOT was high (or not yet seen low)
.equ PEND, 0x04                 ; an acknowledgement waits; r3, r4, ID12 are its
.equ CAND, 0x08                 ; this frame is a Message 6 / 12 to us so far
.equ ID12, 0x10                 ; ... a 12
.equ INF, 0x20                  ; between flags (sending: no stuffing)
.equ PH1, 0x40                  ; sending: bits 7:6 count three bits
.equ PH3, 0xC0

; FCS register after a good frame (F0B8) and six more bits 0 1 1 1 1 1 of the
; end flag, and the octet register with just these six bits in it.
.equ FCSOK, 0x9F0B
.equ SIXBITS, 0xF802

; Receiving: r0 octet (bits enter at bit 15, marker from bit 7), r1 time
; limit / 1s, r2 FCS, r3 r4 octets 1..4 (source MMSI, sequence number),
; r5 octets since the flag, r6 flags, r7 scratch.
start:  ldi   r6, SP
        bp0   RXD, st1
        ori   r6, LEVEL
st1:    ldi   r5, 0
        ldi   r1, T7
        ldi   r7, RXP
        sett  r7

poll:   inr   r7, RXD
        xor   r7, r6
        andi  r7, LEVEL
        bne   edge
        bp1   SLOT, slot
        andi  r6, 0xFF - SP
poll2:  rdt   r7
        cmp   r7, r1
        bcs   poll
; no edge for another bit: a 1
        cmpi  r1, T7
        bcc   idle
        addi  r1, TB
        cmpi  r1, T6
        beq   poll              ; the sixth 1 is no data: a flag, or an abort
        bcc   abort
        xori  r2, 1
        setc
        bra   shift
idle:   setd  0
        bra   poll

; SLOT is high
slot:   ldi   r7, SP
        tst   r6, r7
        bne   poll2
        ori   r6, SP
        ldi   r7, PEND
        tst   r6, r7
        bne   send
        bfne  send
        bra   poll2             ; nothing to send: go on receiving

; a level change: a 0
edge:   setd  0
        xori  r6, LEVEL
        mov   r7, r1
        ldi   r1, T0
        cmpi  r7, T5
        beq   poll              ; the stuffed 0
        cmpi  r7, T6
        beq   flag
        clc
shift:  rcr   r0
        shr   r2
        bcc   sh1
        ldw   r7, 0x8408
        xor   r2, r7
sh1:    mov   r7, r0
        andi  r7, 0xFF
        bne   poll

; eight bits
        ldi   r7, INF
        tst   r6, r7
        beq   onext
        cmpi  r5, 128
        bcc   abort             ; longer than any message
        swap  r0
        push  r0
        cmpi  r0, 0x10
        bne   oc1
        push  r0
oc1:    cmpi  r5, 0
        bne   oc2
        andi  r6, 0xFF - CAND   ; octet 0: message ID
        ldi   r7, PEND
        tst   r6, r7
        bne   ocd
        andi  r6, 0xFF - ID12
        andi  r0, 0xFC
        cmpi  r0, 6 << 2
        beq   oid
        cmpi  r0, 12 << 2
        bne   ocd
        ori   r6, ID12
oid:    ori   r6, CAND
        bra   ocd
oc2:    ldi   r7, CAND
        tst   r6, r7
        beq   ocd
        cmpi  r5, 9
        bcc   ocd
        cmpi  r5, 5
        bcc   oc3
        mov   r7, r4            ; octets 1 to 4: r3:r4 = r3:r4 << 8 | octet
        swap  r7
        andi  r7, 0xFF
        andi  r3, 0xFF
        swap  r3
        or    r3, r7
        andi  r4, 0xFF
        swap  r4
        or    r4, r0
        bra   ocd
oc3:    ldi   r7, M0            ; octets 5 to 8: the destination
        cmpi  r5, 5
        beq   oc4
        ldi   r7, M1
        cmpi  r5, 6
        beq   oc4
        ldi   r7, M2
        cmpi  r5, 7
        beq   oc4
        ldi   r7, M3
        andi  r0, 0xFC
oc4:    cmp   r0, r7
        beq   ocd
        andi  r6, 0xFF - CAND
ocd:    inc   r5
onext:  ldi   r0, 0x80
        bra   poll

; a flag: ends a frame and starts one
flag:   ori   r6, INF
        cmpi  r5, 0
        beq   fopen
        cmpi  r5, 9
        bcs   fbad
        ldw   r7, SIXBITS
        cmp   r0, r7
        bne   fbad
        ldw   r7, FCSOK
        cmp   r2, r7
        bne   fbad
        ldi   r0, 0x03
        call  close
        cmpi  r5, 11            ; octets 0 to 8 and the FCS
        bcs   fopen
        ldi   r7, CAND
        tst   r6, r7
        beq   fopen
        ori   r6, PEND
        bra   fopen
; broken off, or too long: wait for the next flag
abort:  andi  r6, 0xFF - INF
        cmpi  r5, 0
        beq   fopen
fbad:   ldi   r0, 0x04
        call  close
fopen:  ldi   r0, 0x80
        ldi   r5, 0
        ldw   r2, 0xFFFF
        jmp   poll

close:  ldi   r7, 0x10
        push  r7
        push  r0
        ret

; Sending: r0 octet with a marker above it, r1 1s left before a stuffed 0,
; r2 FCS, r5 count, r6 flags, r7 scratch.
send:   set   PTT
        ldi   r7, TXP
        sett  r7
        cmpi  r5, 0
        beq   snd1
        ldi   r0, 0x04          ; a frame was coming in: broken off
        call  close
snd1:   andi  r6, PEND + ID12
        ori   r6, INF
        bp0   TXD, snd2
        ori   r6, LEVEL
snd2:   ldi   r7, 6             ; TXD starts 8 bits after SLOT
snd3:   waitd K                 ; timing: a PUSH only if RXD broke the rule before SLOT
        djnz  r7, snd3
        waitd K - LEAD
        ldi   r5, 3
snd4:   ldi   r0, 0xAA          ; training sequence, first bit 0
        call  sb
        djnz  r5, snd4
        ldi   r0, 0x7E
        call  sb
        andi  r6, 0xFF - INF    ; the flag's last 0 has set r1
        ldw   r2, 0xFFFF
        ldi   r7, PEND
        tst   r6, r7
        beq   host

        ldi   r0, 7 << 2        ; acknowledgement
        ldi   r7, ID12
        tst   r6, r7
        beq   ack1
        ldi   r0, 13 << 2
ack1:   call  sb
        ldi   r0, M0
        call  sb
        ldi   r0, M1
        call  sb
        ldi   r0, M2
        call  sb
        ldi   r0, M3
        call  sb
        mov   r0, r3
        swap  r0
        call  sb
        mov   r0, r3
        call  sb
        mov   r0, r4
        swap  r0
        call  sb
        mov   r0, r4
        call  sb
        bra   fcs

host:   pop   r5                ; host message
        bra   hst2
hst1:   pop   r0
        call  sb
hst2:   dec   r5
        bcc   hst1

fcs:    not   r2
        mov   r3, r2
        mov   r0, r3
        call  sb
        mov   r0, r3
        swap  r0
        call  sb
        ori   r6, INF
        ldi   r0, 0x7E
        call  sb
        ldi   r7, 3             ; the last bit, and two more
off:    waitd K
        djnz  r7, off
        clr   PTT
        jmp   start

; send octet r0, low bit first; a stuffed 0 follows five 1s unless INF
sb:     ldih  r0, 1
sb1:    shr   r0
        bcc   sb2
        dec   r1
        xori  r2, 1
        bra   sb3
sb2:    xori  r6, LEVEL
        ldi   r1, 5
sb3:    shr   r2
        bcc   sb4
        ldw   r7, 0x8408
        xor   r2, r7
sb4:    addi  r6, PH1
        mov   r7, r6
        andi  r7, PH3
        cmpi  r7, PH3
        beq   sb5
        waitd K                 ; timing: POP, the host fills the inbox as fast as it has room
        bra   sb6
sb5:    andi  r6, 0xFF - PH3
        waitd K + KX            ; timing: POP, as above
sb6:    outr  TXD, r6
        cmpi  r1, 0
        bne   sb7
        ldi   r7, INF
        tst   r6, r7
        bne   sb7
        xori  r6, LEVEL
        ldi   r1, 5
        bra   sb4
sb7:    cmpi  r0, 1
        bne   sb1
        ret
