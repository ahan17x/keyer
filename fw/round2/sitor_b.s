; sitor_b.s: a half-duplex SITOR-B (NAVTEX) station, the collective B-mode of
; ITU-R M.625-4 (KR12.23). Thread 0 sends, thread 1 receives.
;
; Pins    uo5 (21)  transmit line, 1 = Y, 0 = B, 0 in stand-by (KR12.4, KR12.5)
;         uo6 (22)  1 while the receiver is phased (KR12.11)
;         ui3 (11)  receive line
; Host    Load, start thread 0 at word 0; it starts thread 1.
;         inbox 0   0x00-0x1F one ITA2 character (bit 0 = position 1, Z = 1,
;                   KR12.7), 0xFF end of the message
;         outbox 1  received characters 0x00-0x1F, 0x80 an error character;
;                   outbox 0 is never written. The host keeps outbox 1 from
;                   filling (a byte that finds it full is lost).
; Clock   CLK_HZ a multiple of 1000, 20 kHz to 65 MHz; 100 Bd (KR12.1). Both
;         timers tick once a millisecond, ten ticks a bit.
;
; Sending (KR12.9, 10, 12, 13, 14, 19). A signal is 7 bits, position 1 in
; bit 0, Y = 1. Signals go out in pairs, a DX and the RX copy of the DX five
; places before (PS2 repeated as PS1). 16 pairs PS2/PS1, CR, LF, the text;
; PS2 while the inbox is empty; four PS2 after every 80 other DX signals;
; at 0xFF 15 pairs with alpha in DX, then 200 ms of 0.
;
; Receiving (KR12.11, 15-18, 20, 21). Each edge of ui3 restarts the bit timer;
; a bit is read 5 ms after the edge and every 10 ms from there. The last 48
; bits stay in r0:r1:r2 (newest = r0 bit 15). Stand-by looks for 28 bits
; 2-1-2-1 or 1-2-1-2 at every bit. Phased: a mutilated signal is set to zero
; there, and eight in the last 16 signals end the reception. Four bits after
; each RX signal it is combined with its DX copy: about 35 ms after its end.
; Two DX alphas in a row end the reception about 245 ms after the second.
;
; Limits  Half duplex. An idle beta (never sent here) gives nothing.
; Facts   KR12.1 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 23

.equ CLK_HZ, 60000000
.equ TICK, CLK_HZ / 1000        ; 1 ms
.assert CLK_HZ >= 20000, "CLK_HZ below 20 kHz"
.assert TICK <= 65535, "CLK_HZ above 65.5 MHz"
.assert TICK * 1000 == CLK_HZ, "CLK_HZ must be a multiple of 1000"

.equ TXP, uo5
.equ PHP, uo6
.equ RXP, ui3
.equ PS1, 0x70                  ; BBBBYYY, also alpha
.equ PS2, 0x19                  ; YBBYYBB
.equ BETA, 0x4C                 ; BBYYBBY
.equ CR, 0x08
.equ LF, 0x02
.equ PAIRS, 16                  ; phasing pairs
.equ RUN, 80                    ; DX signals from one break to the next
.equ ENDS, 15                   ; pairs with alpha in DX
; the newest 16 of the 28 bits that phase the receiver
.equ W21, (PS2 | PS1 << 7 | PS2 << 14 | PS1 << 21) >> 12 & 0xFFFF
.equ W12, (PS1 | PS2 << 7 | PS1 << 14 | PS2 << 21) >> 12 & 0xFFFF

; ---- both threads start here ------------------------------------------------
        start                   ; thread 1 (nothing when thread 1 runs it)
        rds  r0
        andi r0, 0x40           ; which thread is this
        bne  edge

; ==== thread 0: the transmitter ==============================================
; r0 signal or character, r1 bits to send, r2 r3 the next two RX signals << 7,
; r4 PS2 to go in a break (or a loop count), r5 DX signals to the next break
idle:   bfe  idle
        ldw  r2, TICK
        sett r2
        ldw  r2, PS1 << 7       ; the first two RX places are PS1
        mov  r3, r2
        ldi  r4, PAIRS
phase:  call ps2
        djnz r4, phase
        ldi  r0, CR
        call char
        ldi  r0, LF
        call char
        ldi  r5, RUN - 2
        ldi  r4, 4
next:   cmpi r5, 0
        beq  brk                ; a break is due
        bfe  brk                ; the host has nothing yet
        popnb r0
        cmpi r0, 0xFF
        beq  fin
        call char
        dec  r5
        ldi  r4, 4
        bra  next
brk:    call ps2
        djnz r4, next
        ldi  r5, RUN            ; four in a row: count from here,
        ldi  r4, 1              ; and from any PS2 that still follows
        bra  next

fin:    ldi  r4, ENDS
alpha:  ldi  r0, PS1
        call pair
        djnz r4, alpha
        waitd 10
        clr  TXP
        waitd 200
        bra  idle

ps2:    ldi  r0, PS2
        bra  pair

; char: send character r0 in DX. Enter the chain at word r0; the XORs from
; there to its end make the signal.
char:   andi r0, 0x1F
        ldi  r1, chain
        add  r1, r0
        ldi  r0, 0
        jmpr r1
chain:
        xori r0, 0x3C          ; 00 -> 0x15
        xori r0, 0x3A          ; 01 -> 0x29
        xori r0, 0x2B          ; 02 -> 0x13
        xori r0, 0x1B          ; 03 -> 0x38
        xori r0, 0x17          ; 04 -> 0x23
        xori r0, 0x06          ; 05 -> 0x34
        xori r0, 0x03          ; 06 -> 0x32
        xori r0, 0x36          ; 07 -> 0x31
        xori r0, 0x2B          ; 08 -> 0x07
        xori r0, 0x06          ; 09 -> 0x2C
        xori r0, 0x42          ; 0A -> 0x2A
        xori r0, 0x4E          ; 0B -> 0x68
        xori r0, 0x42          ; 0C -> 0x26
        xori r0, 0x06          ; 0D -> 0x64
        xori r0, 0x03          ; 0E -> 0x62
        xori r0, 0x6A          ; 0F -> 0x61
        xori r0, 0x17          ; 10 -> 0x0B
        xori r0, 0x06          ; 11 -> 0x1C
        xori r0, 0x42          ; 12 -> 0x1A
        xori r0, 0x4E          ; 13 -> 0x58
        xori r0, 0x42          ; 14 -> 0x16
        xori r0, 0x06          ; 15 -> 0x54
        xori r0, 0x03          ; 16 -> 0x52
        xori r0, 0x5F          ; 17 -> 0x51
        xori r0, 0x03          ; 18 -> 0x0E
        xori r0, 0x47          ; 19 -> 0x0D
        xori r0, 0x03          ; 1A -> 0x4A
        xori r0, 0x0F          ; 1B -> 0x49
        xori r0, 0x03          ; 1C -> 0x46
        xori r0, 0x06          ; 1D -> 0x45
        xori r0, 0x66          ; 1E -> 0x43
        xori r0, 0x25          ; 1F -> 0x25
; pair: send signal r0 in DX, then the RX signal that is due
pair:   mov  r1, r3
        or   r1, r0
        mov  r3, r2
        cmpi r0, PS2
        bne  keep
        ldi  r0, PS1            ; PS2 is repeated as PS1
keep:   swap r0
        shr  r0
        mov  r2, r0
        ldi  r0, 14
txbit:  shr  r1
        waitd 10
        wrc  TXP
        djnz r0, txbit
        ret

; ==== thread 1: the receiver =================================================
; r0 r1 r2 the last 48 bits, r3 mutilated flags of the last 16 signals (newest
; in bit 0), r4 bit place 0-15 (DX ends at 7, RX at 15) + 16 * ones so far,
; r5 number of ones in r3, + 256 once the first CR or LF is out, r6 r7 work

; stand-by: wait for the other level than the bit just read. An edge that came
; while that bit was looked at counts now, so that no bit phase of a new
; transmission can hide its edges.
last:   mov  r7, r0
        shl  r7
        bcs  high
        bra  low

lost:   clr  PHP                ; to stand-by

; phased: the bit is read in its middle. Wait for the other level than now: an
; edge that came during a long piece of work (20 kHz) is left out.
wait:   bp1  RXP, high
low:    wt1t RXP                ; an edge, or the next bit is due
        bra  seen
high:   wt0t RXP
seen:   bcs  bit
edge:   ldw  r7, TICK
        sett r7
        waitd 5
bit:    setd 10
        rdc  RXP
        rcr  r0
        rcr  r1
        rcr  r2
        bp1  PHP, heard

; stand-by: phased when the last 28 bits are 2-1-2-1 or 1-2-1-2
        mov  r7, r0
        shl  r7
        shl  r7
        xor  r7, r1
        cmpi r7, 16
        bcc  last               ; not the same as 14 bits before
        ldi  r4, 0              ; DX is next
        ldw  r7, W21
        cmp  r0, r7
        beq  phased
        ldi  r4, 8              ; RX is next
        ldw  r7, W12
        cmp  r0, r7
        bne  last
        ldw  r7, 0xFFF0         ; its DX copy came before the phasing:
        and  r1, r7             ; not known
        ldi  r2, 0
phased: ldi  r3, 0
        ldi  r5, 0
        set  PHP
        bra  last

; phased
heard:  mov  r7, r5             ; the count as of the bit before
        andi r7, 0x1F
        cmpi r7, 8
        beq  lost
        inc  r4
        bp0  RXP, zero
        addi r4, 16
zero:   mov  r7, r4
        andi r7, 15
        cmpi r7, 4
        beq  comb
        andi r7, 7
        cmpi r7, 7
        bne  wait

; a signal is complete
        mov  r7, r4
        andi r4, 8
        xori r4, 8              ; next place, no ones
        andi r7, 0x70
        xori r7, 0x30           ; 0 if three ones
        beq  good
        ldw  r6, 0x01FF
        and  r0, r6             ; mutilated: zero
        inc  r5
good:   neg  r7                 ; C = mutilated
        rcl  r3
        bcc  wait
        dec  r5
        bra  wait

; four bits into DX place k + 1: the end of the message, then RX k with DX k - 2
comb:   mov  r6, r1
        andi r6, 0x7F           ; DX k - 1
        mov  r7, r2
        shr  r7
        shr  r7
        andi r7, 0x7F           ; DX k - 2
        cmp  r6, r7
        bne  more
        cmpi r6, PS1
        beq  lost               ; two alphas
more:   mov  r6, r0
        shl  r6
        shl  r6
        shl  r6
        swap r6
        andi r6, 0x7F           ; RX k
        bne  rxok
        mov  r6, r7             ; only the DX copy, or none
rxok:   cmpi r7, 0
        beq  used               ; only the RX copy, or none
        cmp  r6, r7
        beq  used
        cmpi r7, PS2
        bne  differ
        cmpi r6, PS1
        beq  wait               ; a break
differ: ldi  r6, 0
used:   cmpi r6, PS1
        beq  wait
        cmpi r6, PS2
        beq  wait
        cmpi r6, BETA
        beq  wait
; the signals whose positions 2 to 6 are not the character
        ldi  r7, 0x80
        cmpi r6, 0
        beq  out
        ldi  r7, 0x00
        cmpi r6, 0x15
        beq  out
        ldi  r7, 0x01
        cmpi r6, 0x29
        beq  out
        ldi  r7, 0x02
        cmpi r6, 0x13
        beq  out
        ldi  r7, 0x04
        cmpi r6, 0x23
        beq  out
        ldi  r7, 0x08
        cmpi r6, 0x07
        beq  out
        ldi  r7, 0x10
        cmpi r6, 0x0B
        beq  out
        ldi  r7, 0x1F
        cmpi r6, 0x25
        beq  out
        mov  r7, r6             ; the others: B = 1, Y = 0
        shr  r7
        xori r7, 0x1F
        andi r7, 0x1F
out:    cmpi r5, 255
        bcc  print              ; the text has begun
        cmpi r7, CR
        beq  begin
        cmpi r7, LF
        bne  no
begin:  ldih r5, 1
print:  pushnb r7
no:     jmp  wait
