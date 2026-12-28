; mfm_floppy.s - controller of one 5.25 inch MFM floppy drive (ECMA-70 / IBM
; System 34 sectors, 250 kbit/s) on Keyer.
;
; READ finds a sector on the drive's read data and returns its mark, its data and
; the EDC verdict. WRITE finds the sector's identifier and writes a new Data Block
; behind it. Thread 0 does everything; thread 1 and the engines are not used. No
; other pin than the four below is touched.
;
; Pins (1 = active; the line inverters are outside the chip [KR3.29])
;   ui3  RDATA  in   a rising edge is a flux transition [KR3.23]
;   ui4  INDEX  in   1 for 2 to 5.5 ms once a turn [KR3.25]
;   uo5  WDATA  out  a rising edge is a transition to write, pulse 2 us [KR3.21]
;   uo6  WGATE  out  1 while writing [KR3.22]
;
; Host interface: thread 0's inbox (commands, in order) and outbox (answers)
;   (sectors in any order [KR3.20]; one with a wrong identifier EDC is passed over [KR3.28])
;   01 C H S N                    READ   -> mark (FB or F8), 128 << N bytes,
;                                           00 EDC right or 01 EDC wrong
;   02 C H S N mark lo hi data..  WRITE  -> 00 after WGATE is 0 again; the bytes
;                                           data does not fill are 00 [KR3.15]
;   either                               -> 02 alone: a second rising edge of
;                                           INDEX and no such identifier [KR3.27]
;
; How it reads. Each spacing of two transitions is 4, 6 or 8 us [KR3.2, KR3.5,
;   KR3.6] and stays inside its own window [KR3.4, KR3.7, KR3.26], so two fixed
;   limits, near 4.95 and 6.95 us, tell them apart; no clock recovery is needed and
;   a splice [KR3.18] costs only the bits at it. The timer ticks once a slot. "hunt"
;   looks for the spacings of 3 x (A1)* [KR3.9], which no data can make;
;   behind them the decoder runs as a coroutine of the main program: "call getb"
;   continues it where it stopped (r7) and returns with the next byte in r1, the EDC
;   register (r2) already run over it [KR3.8, KR3.12 to KR3.14].
; How it writes. One WAITD and one WRC per half cell (2 us): 12 x 00, 3 x (A1)*,
;   mark, data, EDC, 2 x 4E, beginning 704 us after the identifier [KR3.10, KR3.11,
;   KR3.17]; WGATE is 1 from 2 us before the first 00 to the end of the second 4E.
;
; Limits: N is 1 or 2 [KR3.16]; lo + 256 hi is at most 128 << N; the host must keep
;   up with one byte every 32 us in both directions; CLK_HZ from 16 to 60 MHz, a
;   multiple of 1 MHz. At 16 MHz the next transition is waited for 28 slots after the
;   last at the latest, and comes after 29 or more (1 % rate, 125 ns displacement).

.equ CLK_HZ, 60000000

.equ RDATA, ui3
.equ INDEX, ui4
.equ WDATA, uo5
.equ WGATE, uo6

.equ KHZ,   CLK_HZ / 1000
.equ HC,    CLK_HZ / 500000             ; cycles in a half cell, 2 us
; Limits in slots, counted from the slot that saw the previous transition
.equ T1,    KHZ * 495 / 200000 - 1      ; up to here a spacing is 4 us (then 2 blind slots)
.equ T2,    KHZ * 695 / 200000          ; up to here it is 6 us, above it 8 us
.equ K1,    T1 - 2                      ; SETD two slots behind the transition
.equ KF,    KHZ * 55 / 20000            ; 5.5 us more: no transition came
.equ LONG,  T1 + KF - T2                ; ADDI of this to RDT: C = 1 for 8 us

.equ SYNCS, 0xA28A                      ; 8 6 8 6 4 8 6 8 6 4 8 6 8 6 us, the spacings of 3 x (A1)*
.equ CRCA1, 0xCDB4                      ; the EDC register behind A1 A1 A1

.assert CLK_HZ >= 16000000, "mfm_floppy needs at least 16 MHz"
.assert CLK_HZ <= 60000000, "mfm_floppy is made for at most 60 MHz"
.assert CLK_HZ % 1000000 == 0, "the half cell must be an even number of cycles"
.assert LONG <= 127, "LONG must fit ADDI"

; Registers while searching and reading
;   r0 scratch         r1 byte (hunt: spacings)   r2 EDC           r3 polynomial
;   r4 C, H << 8       r5 S, N << 8               r7 where the decoder goes on
;   r6 bits 2:0 INDEX level changes: even = waits for 0, odd = waits for 1,
;      4 = second rising edge; bit 3 = identifier found (READ); bit 4 = WRITE

        ldw   r3, 0x1021
cmd:    ldi   r0, 2                     ; one tick a slot
        sett  r0
        pop   r0                        ; the command
        ldi   r6, 0
        cmpi  r0, 2
        bne   cmd1
        ldi   r6, 16
cmd1:   inr   r0, INDEX                 ; an INDEX that is 1 now is no new edge
        xori  r0, 1
        or    r6, r0
        pop   r4
        pop   r0
        swap  r0
        or    r4, r0
        pop   r5
        pop   r0
        swap  r0
        or    r5, r0
        setd  K1

; ---- hunt: the spacings go into r1, 1 = 8 us, 0 = 6 us, 00 = 4 us. (Two of 6 look
; like one of 4, but 8 6 8 is against the line code already, and is there 3 times.)
hunt:   wtrt  RDATA
        bcc   h4
        setd  KF
        wtrt  RDATA                     ; no transition at all counts as 8 us
        rdt   r0
        setd  K1
        addi  r0, LONG
        rcl   r1
        bra   hseen
h4:     setd  K1
        shl   r1
        shl   r1
hseen:  ldw   r0, SYNCS
        cmp   r1, r0
        beq   sync
        inr   r0, INDEX
        xor   r0, r6
        shr   r0
        bcs   hunt                      ; not the level waited for
        inc   r6
        mov   r0, r6
        andi  r0, 15
        cmpi  r0, 4
        bne   hunt

; ---- not found
        ldi   r0, 2
        push  r0
        cmpi  r6, 16
        bcs   cmd                       ; READ
        call  whead
        beq   cmd
drop:   pop   r0
        djnz  r4, drop
        bra   cmd

; mark -> r1, data length -> r4, Z = 1 if it is 0
whead:  pop   r1
        pop   r4
        pop   r0
        swap  r0
        or    r4, r0
        ret

; ---- the decoder. "one": the last transition was a ONE. "zero": it was the
; boundary before a ZERO that is not in r1 yet.
getb:   ldi   r1, 0                     ; the 1 leaves at the top with the 8th bit
        ldih  r1, 1
        jmpr  r7

zero:   wtrt  RDATA
        bcc   e0
        setd  KF
        wtrt  RDATA
        setd  K1 + 1
        bra   e01

one:    wtrt  RDATA
        bcc   e1
        setd  KF
        wtrt  RDATA
        rdt   r0
        setd  K1
        addi  r0, LONG
        bcc   e0x
e01:    shl   r2                        ; bits 0 1
        bcc   e01a
        xor   r2, r3
e01a:   shl   r1
        bcc   e1x
        ldi   r7, e1x
        ret
e1x:    shl   r2                        ; bit 1
        bcs   e1a
        xor   r2, r3
e1a:    setc
        rcl   r1
        bcc   one
        ldi   r7, one
        ret
e1:     setd  K1
        bra   e1x
e0:     setd  K1
e0x:    shl   r2                        ; bit 0
        bcc   e0a
        xor   r2, r3
e0a:    shl   r1
        bcc   zero
        ldi   r7, zero
        ret

; ---- behind 3 x (A1)*
sync:   ldi   r7, one
        ldw   r2, CRCA1
        call  getb
        cmpi  r1, 0xFE
        beq   ident
        mov   r0, r6
        andi  r0, 8
        beq   hunt                      ; the Data Block of another sector
        cmpi  r1, 0xFB
        beq   read
        cmpi  r1, 0xF8
        bne   hunt

; ---- READ: the Data Block
read:   push  r1
        mov   r4, r5
        swap  r4
        andi  r4, 3
        swap  r4                        ; 256 N = 128 << N for N = 1, 2
rdata:  call  getb
        push  r1
        djnz  r4, rdata
        call  getb
        call  getb
        delay 255                       ; the last cell may have 2 us to go
        mov   r0, r2
        beq   rstat
        ldi   r0, 1
rstat:  push  r0
        jmp   cmd

; ---- an identifier
ident:  andi  r6, 0xF7
        call  getb
        mov   r0, r4
        andi  r0, 0xFF
        cmp   r0, r1
        bne   nomat
        call  getb
        mov   r0, r4
        swap  r0
        andi  r0, 0xFF
        cmp   r0, r1
        bne   nomat
        call  getb
        mov   r0, r5
        andi  r0, 0xFF
        cmp   r0, r1
        bne   nomat
        call  getb
        mov   r0, r5
        swap  r0
        andi  r0, 0xFF
        cmp   r0, r1
        bne   nomat
        call  getb
        call  getb
        mov   r0, r2
        bne   nomat
        cmpi  r6, 16
        bcc   write
        ori   r6, 8
nomat:  jmp   hunt

; ---- WRITE
;   r0 scratch, byte   r1 bit 15 = last bit, then the bits to send   r2 EDC
;   r3 polynomial      r4 data bytes left    r5 bytes 00 behind them
;   r6 bits left       r7 0x4000
write:  call  whead                     ; the host has sent these long ago
        ldi   r0, HC
        sett  r0
        swap  r1                        ; the mark behind the last bit of (A1)*, a 1
        shr   r1
        ldi   r0, 0
        ldih  r0, 0x80
        or    r1, r0
        swap  r5
        andi  r5, 3
        swap  r5
        sub   r5, r4
        ldw   r2, CRCA1
        waitd 176                       ; 704 us = 352 half cells to the first 00
        waitd 175
        set   WGATE
        ldi   r7, 12
wzero:  ldw   r0, 0xAAAA
        call  wraw
        djnz  r7, wzero
        ldi   r7, 3
wsync:  ldw   r0, 0x4489
        call  wraw
        djnz  r7, wsync
        ldw   r7, 0x4000
        call  wbits                     ; the mark
        tst   r4, r4
        beq   wpad                      ; no data: r5 is not 0
wdata:  popnb r0
        call  wbyte
        djnz  r4, wdata
wfill:  tst   r5, r5
        beq   wedc
wpad:   ldi   r0, 0
        call  wbyte
        djnz  r5, wpad
wedc:   mov   r0, r2                    ; twice (r4 is 0): sending the high byte
        swap  r0                        ; moves the low byte up
        andi  r0, 0xFF
        call  wbyte
        xori  r4, 1
        bne   wedc
wgap:   ldi   r0, 0x4E                  ; twice
        call  wbyte
        xori  r4, 1
        bne   wgap
        waitd 1
        clr   WGATE
        push  r4                        ; 00
        jmp   cmd

wraw:   ldi   r6, 16                    ; 16 half cells from r0
wraw1:  shl   r0
        waitd 1
        wrc   WDATA
        djnz  r6, wraw1
        ret

wbyte:  swap  r0
        shr   r0
        or    r1, r0
wbits:  ldi   r6, 8
wbit:   cmp   r1, r7                    ; C = 1: two ZEROs, a transition between them
        waitd 1
        wrc   WDATA
        shl   r1
        mov   r0, r1
        xor   r0, r2
        shl   r2
        shl   r0
        bcc   wbit1
        xor   r2, r3
wbit1:  mov   r0, r1
        shl   r0
        waitd 1
        wrc   WDATA
        djnz  r6, wbit
        ret
