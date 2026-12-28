; iso14443a: a contactless card, ISO/IEC 14443 Type A, PICC side, 106 kbit/s.
;
; What it does. Keyer is the card. Thread 0 receives the reader's modified
; Miller frames, checks parity and CRC_A, keeps the states IDLE, READY, ACTIVE,
; HALT (READY* and ACTIVE* too), answers REQA/WUPA (ATQA 01 00), ANTICOLLISION
; at every split of UID CL1 (k = 0 to 39), SELECT (SAK 00 and
; CRC_A) and, in ACTIVE, every correct frame with bytes from the host. Answers
; are Manchester on a subcarrier of fc/16. Thread 1 is not used.
;
; Pins. ui3 RX in (1 = carrier, 0 = pause), uo5 LM out (1 = loaded).
; State kept on free outputs: uo2 HALTED ("idle" means HALT), uo3 READY,
; uo4 ACTIVE (wins over READY), uo6 PAR (the received parity bit), uo7 LAST
; (the last bit received; while sending, the bit being sent).
;
; Host. Inbox 0: 4 UID bytes, uid0 first; then for each correct ACTIVE frame
; but HLTA the length L (1 to 254) and L bytes (their CRC_A is added here).
; Outbox 0, ACTIVE only: 01 b for each byte with its parity bit, then
; 02 00 answered, 02 02 HLTA, 02 01 anything else.
;
; Timing. The bit gaps are taken from the rises of RX (all pauses have one
; length). The timer restarts at each rise with a tick of about 32/fc: gaps of
; 128, 192, 256/fc are 3, 5, 7 ticks, 10 ticks without a rise end the frame.
; The first loaded edge comes KT ticks, a quiet half bit and TOFF after the last
; rise, 2 ticks (64/fc) more if the last bit was a 1; n is always 9. Aim:
; 0.2 us after the grid. The answer runs on a timer of 1 cycle per tick;
; a bit is BITI + BITF/256 cycles, the fraction carried in r2's high byte.
;
; Limits. CLK_HZ 60 or 50 MHz (TICK is a whole number of cycles that happens to
; fit both; another clock needs R2 measured again). Single size UID, cascade
; level 1 only. A correct 4-byte ACTIVE frame 50 xx is taken as HLTA. An NVB that does not fit its frame counts as an error. The
; host must keep the inbox filled during an answer and read the outbox.
;
; Facts (TASK.md): KR22.1 to KR22.16, KR22.18 to KR22.23.
;
; Registers, receiving: r0 bits shifted in from the top over a marker, r1 CRC,
; r2 16 * bytes in the low part, high byte: in READY the NVB, in ACTIVE 20 if
; byte 0 was 50, C0 after an error; r3 byte, r4 r5 scratch, r6 uid1:uid0,
; r7 uid3:uid2. Sending: r0 bits left over a marker, r1 CRC, r2 low: bytes left
; (UID: index as above), r2 high: the bit clock's fraction.

        .equ CLK_HZ, 60000000
        .equ RX, ui3
        .equ LM, uo5
        .equ HALTED, uo2
        .equ READY, uo3
        .equ ACTIVE, uo4
        .equ PAR, uo6
        .equ LAST, uo7

        .equ BIT256, (CLK_HZ * 512 + 105937) / 211875   ; 128/fc in 1/256 cycle
        .equ BITI, BIT256 / 256
        .equ BITF, BIT256 % 256
        .equ SUB, (CLK_HZ * 16 + 6780000) / 13560000    ; 16/fc, one subcarrier period
        .equ TON, SUB / 2                               ; loaded
        .equ TOFF, SUB - TON                            ; not loaded
        .equ QUIET, BITI - 4 * SUB                      ; the half bit without pulses
        .equ Q2, (QUIET > 255) * (QUIET - 255)
        .equ Q1, QUIET - Q2
        .equ FDT, (CLK_HZ * 293) / 3390000 + CLK_HZ / 5000000   ; 1172/fc + 0.2 us
        .equ LAT, 19                                    ; synchroniser and instructions
        .equ KT, 34                                     ; ticks from the last rise
        .equ TICK, (FDT - QUIET - TOFF - LAT + KT / 2) / KT     ; about 32/fc
        .equ TOUT, 10                                   ; ticks: the frame has ended
        .assert TICK * 9 / 2 * 13560 < CLK_HZ / 1000 * 170, "TICK too long for the bit gaps"
        .assert QUIET >= 230, "too slow a clock to prepare a byte in half a bit"

start:  pop   r6                ; the UID
        pop   r4
        swap  r4
        or    r6, r4
        pop   r7
        pop   r4
        swap  r4
        or    r7, r4            ; the field's own rise then reads as an empty frame: ignored in IDLE

; ---- receive a frame
home:   clr   READY             ; back to IDLE or HALT
        clr   ACTIVE
idle:   ldw   r0, 0x0200        ; marker: 9 bits and the start bit
        ldw   r1, 0x6363
        ldi   r2, 0
        ldi   r4, 0             ; the start bit is taken as a gap of 128/fc
        clr   LAST              ; ... after a 0
        wtr   RX
        bra   rxs
rx:     wtrt  RX
        bcs   fend
        rdt   r4                ; ticks since the last rise - TOUT
rxs:    ldi   r5, TICK
        sett  r5
        setd  TOUT
        addi  r4, TOUT - 5      ; C = 0: 128/fc, else r4 = 0, 1: 192/fc, 2, 3: 256/fc
        bcs   long
        rdc   LAST              ; the same bit again
add:    wrc   LAST
        rcr   r0
        bcc   rx
        call  ext
        bra   proc
long:   bp0   LAST, add         ; after a 0, 192/fc: a 1 (C is 1)
        clc                     ; after a 1: a 0, then 0 (192/fc) or 1 (256/fc)
        rcr   r0
        bcs   long9
        shr   r4
        shr   r4                ; C = the second bit
        bra   add
long9:  call  ext               ; the first of the two ended a byte
        shr   r4
        shr   r4
        wrc   LAST
        rcr   r0

; ---- a byte r3 with its parity bit
proc:   bp1   ACTIVE, pact
        bp0   READY, pcrc
        cmpi  r2, 0x10
        beq   pnvb
        ldi   r4, 0x93          ; byte 0 must be 93
        bcs   pcmp
        call  uid               ; bytes 2 to 6 must be UID CL1
        bcc   pcrc
pcmp:   cmp   r3, r4
        bne   perr
        bra   pcrc
pnvb:   mov   r4, r3            ; byte 1: keep NVB
        swap  r4
        or    r2, r4
        bra   pcrc
pact:   ldi   r4, 1             ; to the host
        push  r4
        push  r3
        mov   r4, r3
        xori  r4, 0x50
        or    r4, r2
        bne   pcrc
        ldih  r2, 0x20          ; byte 0 is 50: HLTA if the frame is right
pcrc:   call  form              ; CRC; C = 1 if the parity bit must be 0
        bcs   podd
        bp1   PAR, pok
        bra   perr
podd:   bp0   PAR, pok
perr:   ldih  r2, 0xC0
pok:    addi  r2, 0x10
        bra   rx

; ---- ACTIVE: HLTA, or a wrong frame
fhlt:   set   HALTED
        ldi   r5, 2
fbad:   push  r5
        bra   home

; ---- READY: ANTICOLLISION, or a wrong frame
anti:   call  uid               ; r4 = the byte with the split
        bcc   home              ; 5 whole bytes or more
        mov   r5, r2
        swap  r5
        xor   r5, r2
        andi  r5, 0xFF          ; NVB xor 16 * bytes: the bits of the last part
        cmpi  r5, 8
        bcc   home              ; NVB does not fit, or an error before
        inc   r5
        mov   r1, r5
        ldw   r3, 0x0100        ; build r0 as it must be from the UID
        bra   anti2
anti1:  shr   r4
        rcr   r3
anti2:  djnz  r5, anti1         ; bound 7
        cmp   r3, r0
        bne   home
        call  uid
        mov   r3, r4
        mov   r0, r1
        bra   first

; ---- the frame has ended
fend:   bp1   LAST, fe1
        shl   r0                ; the last 0 was the end bit E
fe1:    mov   r4, r0
        swap  r4
        xori  r4, 1             ; 0 if r0 = 0100: no part of a byte left
        or    r1, r4            ; Z = 1: whole bytes and a right CRC
        bp1   ACTIVE, fact
        bp1   READY, frdy
        tst   r2, r2            ; IDLE, HALT: short frames only
        bne   idle
        ldw   r4, 0x4C02        ; 26 = REQA (7 bits over the marker)
        cmp   r0, r4
        bne   fwup
        bp0   HALTED, atqa
fwup:   ldih  r4, 0xA4          ; 52 = WUPA
        cmp   r0, r4
        bne   idle
atqa:   ldi   r1, 1             ; 01 00 goes out as if it were a CRC
        ldi   r2, 1
        ldi   r3, 1
        bra   first1

frdy:   bne   anti
        ldw   r4, 0x7090        ; SELECT: NVB 70, 9 bytes (93 and the UID are checked)
        cmp   r2, r4
        bne   anti
        set   ACTIVE
        ldi   r2, 2
        ldi   r3, 0             ; SAK
        bra   firstc

fact:   ldi   r4, 2
        push  r4
        ldi   r5, 1
        bne   fbad              ; Z from fe1
        addi  r2, -0x30
        shl   r2
        bcs   fbad              ; an error, or fewer than 3 bytes
        ldw   r4, 0x4020        ; (2040 - 30) * 2: 4 bytes, the first 50
        cmp   r2, r4
        beq   fhlt
        ldi   r5, 0
        push  r5
        pop   r2                ; L
        inc   r2                ; bytes after the first, CRC included
        pop   r3

; ---- send: r3 first byte, r0 = 1 + its bits not to be sent, r2 bytes after it
firstc: ldw   r1, 0x6363
first1: ldi   r0, 1
first:  call  form
        bra   first3
first2: shr   r3
first3: djnz  r0, first2        ; bound 7
        setc
        rcl   r3                ; the start bit
        ldi   r4, 1
        bp0   LAST, first4
        waitd 2                 ; timing: the reader's pauses and the host's bytes come before it
first4: waitd KT - TOUT         ; timing: the reader's pauses and the host's bytes come before it
        sett  r4                ; from here on the deadline counts cycles
        set   LAST              ; tx: no pulses to finish
send:   call  tx                ; back in the quiet half of the last bit
        bp1   ACTIVE, ncount
        bp1   READY, nanti
ncount: mov   r4, r2
        andi  r4, 0xFF
        beq   fin
        dec   r2
        cmpi  r4, 3
        bcs   ntail
        pop   r3
        bra   nform
ntail:  mov   r3, r1            ; form over it leaves the CRC's high byte in r1
        andi  r3, 0xFF
nform:  call  form
        bra   send
nanti:  addi  r2, 0x10
        call  uid
        bcc   fin
        mov   r3, r4
        call  parity
        bra   send
fin:    ldi   r3, 0
        call  tx                ; the last bit's second half
        set   READY             ; (ACTIVE wins)
        jmp   idle

; tx: finish the last bit, then send the word r3 (marker on top) up to the
; quiet half of its last bit. A 0 has its pulses after the quiet half, a 1 before.
tx:     mov   r0, r3
txq:    waitd Q1                ; timing: the host keeps the inbox filled
        waitd Q2
        bp1   LAST, txnext
burst:  ldi   r4, 4
txb:    waitd TOFF
        set   LM
        waitd TON
        clr   LM
        djnz  r4, txb
        bp1   LAST, txfrac
txnext: shr   r0
        beq   txret             ; nothing more: the end
        wrc   LAST
        bcs   burst
txfrac: ldw   r4, BITF << 8
        add   r2, r4
        bcc   txlp
        waitd 1
txlp:   cmpi  r0, 1
        bne   txq
txret:  ret

; form: r1 = CRC_A over the byte r3; then parity.
form:   xor   r1, r3
        ldw   r4, 0x8408
        ldi   r5, 8
form1:  shr   r1
        bcc   form2
        xor   r1, r4
form2:  djnz  r5, form1
; parity: r3 = marker, odd parity, byte; C = not the parity bit. Needs r5 bit 0 = 0.
parity: mov   r4, r3
par1:   xor   r5, r4
        shr   r4
        bne   par1              ; bound 7
        shr   r5
        ldih  r3, 3
        bcc   par2
        ldih  r3, 2
par2:   ret

; ext: r0's nine bits to PAR and r3, r0 empty.
ext:    mov   r3, r0
        shl   r3
        wrc   PAR
        swap  r3
        ldw   r0, 0x0100
        ret

; uid: r4 = byte r2 (low) / 16 - 2 of UID CL1, C = 1; or C = 0 past the last. r5 bit 0 = 0.
uid:    mov   r5, r2
        andi  r5, 0xFF
        cmpi  r5, 0x70
        bcc   uid3
        mov   r4, r6
        cmpi  r5, 0x40
        bcs   uid1
        mov   r4, r7
        cmpi  r5, 0x60
        bcs   uid1
        xor   r4, r6            ; BCC
        mov   r5, r4
        swap  r5
        xor   r4, r5
uid1:   andi  r5, 0x10
        beq   uid2
        swap  r4
uid2:   andi  r4, 0xFF
        setc
uid3:   ret
