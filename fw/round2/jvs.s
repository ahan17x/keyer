; jvs.s: one JVS I/O board (JAMMA Video Standard, 3rd edition), thread 0 only.
;
; What it does. Listens on the RS-485 pair at 115200 8N1 for the packets
; E0, node, count, data..., SUM, undoes the marker code (D0 x -> x + 1; a bare
; E0 always starts a new packet, KR14.8, KR14.9, KR14.11) and acts on those
; for node FF and for its own address:
;   FF, F0 D9         reset: address forgotten, SNS_OUT 0, no answer (KR14.23, KR14.29)
;   FF, F1 n          set address: taken if Keyer has none, SNS_IN is 0 and n is
;                     01..1F (KR14.4, KR14.24, KR14.27); answer 01 01, SNS_OUT 1
;                     during it (KR14.15, KR14.28). The same with a wrong SUM:
;                     answer 03, no address taken.
;   FF, anything else nothing
;   own address       to the host; right SUM: the host's reply is the answer,
;                     wrong SUM: answer 03 (KR14.14, KR14.32)
;   other nodes       nothing (KR14.12)
;
; Pins. 21 (uo5) TX, 22 (uo6) DE, 23 (uo7) SNS_OUT, 11 (ui3) RX, 12 (ui4) SNS_IN
; (KR14.3, KR14.26 levels are made outside the chip).
;
; Host interface (thread 0, start at address 0).
;   outbox, per packet to the own address: E0, then count and data in the
;     marker code, then the verdict 00 (right SUM) or 01 (wrong SUM). A packet
;     cut short by a new E0 leaves a beginning of this and no verdict.
;   inbox, per verdict 00: count (02..FF), then count - 1 bytes, plain, status
;     first. Keyer adds E0, node 00, the marker code and SUM (KR14.5 to KR14.7).
;
; Answer timing, from the end of the request (KR14.17 to KR14.21): DE rises
; and the verdict comes after 2.5 bits (22 us), the first start bit after 16.5
; bits (143 us) or when the reply's count is there, if later; characters follow
; without a gap; DE falls less than 1 us after the last stop bit.
;
; Limits. CLK_HZ 25 to 110 MHz. The host must empty the outbox about as fast as
; characters arrive (87 us each, 16 bytes of slack), and must give a reply for
; every verdict 00: Keyer holds DE until it has it, with no timeout. A reply
; count of 00 is not allowed. Senders may be 1% off (KR14.33 unverified; tested
; to that). The stop bit's level is not checked. Wire: KR14.1, KR14.2.

.equ CLK_HZ, 60000000
.equ BAUD,   115200
.equ BIT,    (CLK_HZ + BAUD / 2) / BAUD     ; cycles per bit, rounded
.equ HALF,   BIT / 4 - 4                    ; DELAY of half a bit, less the way from the edge to SETT
.assert CLK_HZ >= 25000000, "jvs.s needs CLK_HZ >= 25 MHz (0.3 us edge accuracy)"
.assert HALF <= 255, "jvs.s: CLK_HZ too high for the half-bit DELAY"

.equ TX,      uo5
.equ DE,      uo6
.equ SNS_OUT, uo7
.equ RX,      ui3
.equ SNS_IN,  ui4

.equ SYNC, 0xE0
.equ MARK, 0xD0

; r0 character or byte      r1 sum                 r2 characters left / count / n
; r3 own address, >= 0x200: none                   r4 bit counter
; r5 marker code: in getc 1 after a D0, in emit the second character or 0
; r6 BIT                    r7 first data byte; in an answer its constant byte, 0: from the inbox

        set   TX                ; idle level, before DE can rise
        ldw   r6, BIT
        ldih  r3, 2             ; no address

; ---- between packets: getc leaves for `packet` when it sees E0
hunt:   call  getc
        bra   hunt

packet: call  getc              ; node
        mov   r1, r0
        cmp   r0, r3
        beq   own
        cmpi  r0, 0xFF
        bne   hunt

; ---- node FF: only packets with two data bytes mean anything
        call  getc
        add   r1, r0
        cmpi  r0, 3
        bne   hunt
        call  getc
        add   r1, r0
        mov   r7, r0            ; F0 or F1
        call  getc
        add   r1, r0
        mov   r2, r0            ; D9 or the address
        call  getc              ; SUM; it is now the middle of the last stop bit
        sub   r1, r0
        cmpi  r7, 0xF1
        beq   setadr
        cmpi  r7, 0xF0
        bne   hunt
        cmpi  r2, 0xD9
        bne   hunt
        andi  r1, 0xFF
        bne   hunt
        waitd 1                 ; past the end of the stop bit
        ldih  r3, 2             ; reset: forget the address
        clr   SNS_OUT
        bra   hunt

setadr: tstp  SNS_IN
        bne   hunt              ; the next board has no address yet: not our turn
        cmpi  r3, 0xFF
        bcs   hunt              ; we have an address
        cmpi  r2, 0x20
        bcc   hunt
        cmpi  r2, 0
        beq   hunt
        andi  r1, 0xFF
        bne   sadbad
        mov   r3, r2            ; taken: answer 01 01
        ldi   r7, 1
        ldi   r2, 3
        bra   sadans
sadbad: ldi   r7, 3             ; answer 03
        ldi   r2, 2
sadans: waitd 3
        set   DE
        cmpi  r3, 0xFF
        bcc   answer
        set   SNS_OUT
        bra   answer

; ---- a packet to the own address
own:    ldi   r0, SYNC
        push  r0
        call  getc              ; count
        mov   r2, r0
        beq   hunt              ; 0 is no count
own1:   call  emit              ; count or data: into the sum and to the host
        call  getc
        dec   r2
        bne   own1
        sub   r1, r0            ; that was SUM
        ldi   r0, 0             ; verdict 00, the reply comes from the inbox
        ldi   r7, 0
        andi  r1, 0xFF
        beq   own2
        ldi   r0, 1             ; verdict 01, the answer is 03
        ldi   r7, 3
        ldi   r2, 2
own2:   waitd 3
        set   DE
        push  r0

; ---- the answer: r7 = 0: count and bytes from the inbox, else r2 = count, all bytes r7
answer: waitd 14                ; timing: the push of the verdict finds room, the host keeps up with the wire
        ldi   r1, 0
        cmpi  r7, 0
        bne   ans1
        pop   r2
ans1:   ldi   r0, SYNC
        ldi   r5, 0
        call  out               ; E0 itself is not coded
        ldi   r0, 0
        call  emit              ; node 00
        mov   r0, r2
        bra   ans3              ; count
ans2:   mov   r0, r7
        bne   ans3
        pop   r0
ans3:   call  emit
        dec   r2
        bne   ans2
        mov   r0, r1
        andi  r0, 0xFF
        call  emit              ; SUM
        clr   DE
        bra   hunt

; ---- emit: add r0 to the sum, send it in the marker code: to the wire while
; DE is 1, else to the outbox. out: the same for the plain character r0, then
; r5 if that is not 0. Uses r0, r4, r5.
emit:   add   r1, r0
        ldi   r5, 0
        cmpi  r0, SYNC
        beq   emit1
        cmpi  r0, MARK
        bne   out
emit1:  dec   r0
        mov   r5, r0
        ldi   r0, MARK
out:    bp1   DE, wire
        push  r0
        bra   out2
wire:   ldih  r0, 1             ; bit 8 is the stop bit
        ldi   r4, 9
        sett  r6
        clr   TX                ; one slot after SETT, as WRC is after WAITD
wire1:  shr   r0
        waitd 1
        wrc   TX
        djnz  r4, wire1
        waitd 1                 ; the whole stop bit
out2:   mov   r0, r5
        ldi   r5, 0
        bne   out
        ret

; ---- getc: the next byte of the packet in r0, marker code undone; returns in
; the middle of its stop bit. Goes to `packet` instead when it is E0. Uses r4, r5.
getc:   ldi   r5, 0
getc1:  wt1   RX
        wt0   RX                ; start bit; a level, so a late arrival still sees it
        delay HALF
        sett  r6
        ldi   r4, 8
getc2:  waitd 1                 ; the middle of a data bit
        rdc   RX
        rcr   r0
        djnz  r4, getc2
        waitd 1                 ; the middle of the stop bit
        swap  r0
        andi  r0, 0xFF
        cmpi  r0, SYNC
        bne   getc3
        jmp   packet
getc3:  add   r0, r5
        cmpi  r5, 0
        bne   getc4
        ldi   r5, 1
        cmpi  r0, MARK
        beq   getc1
getc4:  ret
