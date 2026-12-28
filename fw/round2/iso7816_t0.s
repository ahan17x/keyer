; iso7816_t0.s: Keyer as a smart card (UICC), ISO 7816-3 answer to reset and
; the T = 0 protocol (TASK R2-10). Thread 0 only, tile 0; thread 1 unused.
;
; What it does
;   Measures the etu once, while RST is low: 372 CLK periods against CYC
;   (KR10.2, KR10.3); the timer then ticks four times per etu and nothing
;   depends on CLK_HZ. After RST rises it sends the host's ATR (TS sets the
;   convention for both directions, KR10.4, KR10.5), with TCK if asked
;   (KR10.13, KR10.13b), then takes command headers and runs the host's steps
;   (KR10.14 to KR10.17). A character received with wrong parity gets the error
;   signal and is dropped; a character the terminal signals is sent again, as
;   often as it asks, in the ATR too (KR10.9, KR10.10, KR10.19). RST low while
;   it waits for a start edge is a warm reset (KR10.12, KR10.21).
;
; Pins
;   uio4 (4)  I/O, open drain: pulled low or released, never high (KR10.20)
;   ui3 (11)  CLK, 1 to 5 MHz (KR10.1), at least 4 core cycles a period
;   ui4 (12)  RST, active low
;
; Host interface (thread 0)
;   Inbox, per reset: n (bits 6:0 = ATR bytes from TS on, without TCK; bit 7 =
;   append TCK), the bytes; then the steps of every command:
;     00  send 60                     01 + left bytes  INS, all the bytes
;     02 + 1 byte  INS^FF, the byte   03  INS, receive left characters
;     04  INS^FF, receive one         05 SW1 SW2  the status, command over
;   left starts at P3 (00 = 256 to the terminal, none from it).
;   Outbox: every good character from the terminal: headers and data.
;
; Timing in etu after a start edge (timer ticks = etu / 4)
;   send: bit edges at n, look for the error signal at 11 (KR10.10), next
;     start at 12.25 (KR10.7) or, for a repetition, at 13.25
;   receive: samples at n + 0.5 (KR10.6a), error signal 10.5 to 12.0, listening
;     again from 10.5 (12.25 after an error signal; KR10.7a); own next start
;     at 12.25 or as soon as the host's byte is there
;   TS starts 2 etu (744 CLK) after RST rises (400 to 1200, KR10.12a)
;
; Limits
;   CLK must be constant and run at least 373 periods before RST rises (400 are
;   promised). The outbox holds 16: a host that lets it fill while the terminal
;   sends loses characters. No PPS, no clock stop.
;
; Registers: r0 character, r1 bits/count, r2 parity (bit 0), r3 etu / 4 in
;   cycles, r4 INS (in the ATR: TCK so far), r5 left (in the ATR: count),
;   r6 step, r7 convention (0 direct, FFFF inverse)

.equ CLK_HZ, 60000000           ; not used: all times come from CLK

.equ IO,  uio4
.equ CLK, ui3
.equ RST, ui4

start:  od    IO                ; open drain, released
        ldw   r1, 372
        wtr   CLK
        rdcyc r0
meas:   wtr   CLK               ; two slots a period: 4 core cycles suffice
        djnz  r1, meas
        rdcyc r3
        sub   r3, r0            ; cycles in one etu + 2 (the last DJNZ), 22322 at most
        shr   r3
        shr   r3                ; a quarter etu, rounded by the + 2

; ---- reset: RST is low here, I/O released
reset:  wt1   RST
        sett  r3
        setd  8                 ; TS at 2 etu = 744 CLK
        pop   r5                ; n
        pop   r4                ; TS
        mov   r0, r4
        cmpi  r4, 0x3F          ; C = 1 for 3B
        sbc   r7, r7
        not   r7                ; 3B: 0, 3F: FFFF
atr:    xor   r4, r0            ; TS cancels itself: 0; then T0, T1, ...
        call  send
        dec   r5
        mov   r1, r5
        andi  r1, 0x7F
        beq   atrend
        pop   r0
        bra   atr
atrend: cmpi  r5, 0             ; bit 7 left: append TCK
        beq   cmd
        mov   r0, r4
        call  send

; ---- a command: CLA INS P1 P2 P3, then the host's steps
cmd:    call  recv
        call  recv
        mov   r4, r0            ; INS
        call  recv
        call  recv
        call  recv
        mov   r5, r0
        andi  r5, 0xFF
        bne   step
        ldih  r5, 1             ; P3 = 00: 256

step:   pop   r6
        ldi   r0, 0x60
        cmpi  r6, 0
        beq   null
        cmpi  r6, 5
        beq   status
        mov   r0, r4
        mov   r1, r6
        andi  r1, 1
        bne   ack
        not   r0                ; steps 2 and 4: INS complemented
ack:    call  send
        cmpi  r6, 3
        bcc   rx
tx:     cmpi  r5, 0
        beq   step
        pop   r0
        call  send
        dec   r5
        cmpi  r6, 1
        beq   tx                ; step 1: all of left
        bra   step
rx:     andi  r5, 0xFF          ; P3 = 00 from the terminal: nothing
        beq   step
        call  recv
        dec   r5
        cmpi  r6, 3
        beq   rx                ; step 3: all of left
        bra   step
null:   call  send
        bra   step
status: pop   r0
        call  send
        pop   r0
        call  send
        bra   cmd

; ---- send r0 (kept), not before the deadline; returns 11 etu after the start
; edge with the deadline at 12.25
send:   mov   r1, r0
        mov   r2, r7            ; parity bit on the wire: inverted if inverse
        beq   sdir
        not   r1
        rev8  r1
sdir:   ldih  r1, 1             ; end marker above the 8 bits
        waitd 0                 ; timing: the start edge follows the host's byte when that comes after the deadline
        sett  r3
        clr   IO                ; start edge
sbit:   waitd 4
        shr   r1
        wrc   IO
        bcc   szero
        xori  r2, 1
szero:  cmpi  r1, 1
        bne   sbit              ; bound 7
        waitd 4
        outr  IO, r2
        waitd 4
        set   IO                ; release at 10 etu
        waitd 4                 ; 11 etu
        setd  5                 ; next start at 12.25
        bp1   IO, sdone
        setd  9                 ; the terminal wants it again: at 13.25
        bra   send
sdone:  ret

; ---- receive a good character into r0[7:0] and push it; returns 10.5 etu after
; its start edge with the deadline at 12.25. RST low: a warm reset
recv:   bp0   RST, warm
        bp1   IO, recv
        sett  r3
        ldi   r1, 9
        mov   r2, r7            ; parity: bit 0 ends 0 when good
        waitd 2
        bp1   IO, recv          ; high in mid start bit: no character
rbit:   waitd 4                 ; n + 0.5 etu
        rdc   IO
        bcc   rzero
        xori  r2, 1
rzero:  rcr   r0
        djnz  r1, rbit
        waitd 4                 ; 10.5 etu, the line is released
        shr   r2
        bcc   rgood
        clr   IO                ; wrong parity: error signal, 1.5 etu
        waitd 6
        set   IO
        waitd 1
        bra   recv
rgood:  setd  7                 ; own next start at 12.25
        shl   r0                ; parity out, the byte in 15:8
        swap  r0
        mov   r1, r7
        beq   rdir
        not   r0
        rev8  r0
rdir:   push  r0
        ret

warm:   jmp   reset             ; a BP0 does not reach it
