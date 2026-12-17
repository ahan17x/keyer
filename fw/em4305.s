; em4305.s: reader side of the EM4205/EM4305 125 kHz RFID downlink.
;
; What it does. Thread 0 drives a logic-level 125 kHz carrier (the reader's
; field) on uo5 and sends EM4305 commands by stopping it (100 % OOK):
; lead-in of 525 FC of field, then per command: first field stop (FFS) gap
; of 60 FC, a leading 0, the command bits cc0 cc1 cc2 and even parity, for
; Write Word the address row A0..A3 0 0 P, the four data rows D0..D7 P0 ..
; D24..D31 P3, the column parity PC0..PC7 and a final 0. A 1 is 32 FC of
; field; a 0 is 18 FC of field then a gap of 16 FC. After the final 0's gap
; it sends one FC of field, pushes C to thread 0's outbox and keeps the
; field on for 2050 FC in all before the next command's FFS. With no
; command waiting the field stays on.
;
; Carrier. Timer period = half a FC (CLK_HZ / 250000 cycles). Every FC is
; `waitd 1; set uo5; ...; waitd 1; clr uo5`: each edge lands one slot after
; a tick, so every high and low half is exactly half a FC and rising edges
; are exactly 1 FC apart. A gap of g FC is `waitd 2g` in place of g periods
; (pin low g + 0.5 FC from the falling edge to the next rising edge).
; The first rising edge is half a FC after the start.
;
; Pins. uo5 (pin 21): carrier out. No other pin is used.
;
; Host interface (thread 0 inbox, one command after another):
;   C           1 Login, 2 Write Word, 5 Disable, 6 Protect
;               (C bits 2, 1, 0 = cc0, cc1, cc2)
;   A           Write Word only: address 0..15 (A0 = bit 0; bits 7:4 ignored)
;   D0 D1 D2 D3 the 32-bit argument, little-endian, bit 0 of D0 sent first
; The firmware computes all parity bits, the column parity and the final 0.
; Outbox: C, pushed after the command's last gap has ended (after the next
; rising edge) and before the next FFS (PUSHNB: never stalls the carrier).
;
; Limits. Other values of C are sent as their bits (and Write Word's address
; only for C = 2). The host bytes are polled once per FC while the field
; runs. 9 or more 1s in a row are sent as given but the decoder cannot show
; them (TASK K40.22). Needs FC = CLK_HZ / 125000 even and HALF <= 255
; (CLK_HZ <= 63.75 MHz). At 6 MHz (12 slots a carrier half) the tightest
; path (data row parity bit to the next row's first bit) reaches its WAITD
; in slot 12 of 12: on time, no slot to spare; at 50 and 60 MHz it is 12 of
; 100 and 12 of 120.
;
; Facts relied on (TASK.md ids): K40.1, K40.18 (OOK, bit = 32 FC, FC =
; CLK_HZ/125000); K40.2 (1 = 32 FC field); K40.3, K40.4, K40.21 (0 = 18 FC
; field then a 16 FC stop); K40.5, K40.6 (FFS 60 FC, inside 55..100);
; K40.7 (FFS followed by a 0); K40.8 (command bits and parity); K40.9
; (address row); K40.10, K40.11 (data rows, row and column parity, final 0,
; LSB first); K40.12 - K40.14 (which commands carry what); K40.15 - K40.17,
; K40.22 (lead-in 525 FC, 2050 FC of field after each command); K40.20
; (a carrier, not a level); K40.24 (datasheet order sent).

        .equ CLK_HZ, 60000000
        .equ FC, CLK_HZ / 125000        ; cycles a field period
        .equ HALF, FC / 2               ; timer period: half a FC
        .equ LEADIN, 525                ; FC of field before the first FFS
        .equ AFTER, 2049                ; FC of field after the push (2050 after the last gap)
        .equ FFS2, 120                  ; FFS gap, 60 FC, in half-FC ticks
        .equ GAP2, 32                   ; 0-bit gap, 16 FC, in half-FC ticks
        .equ ANT, uo5

        .assert FC % 2 == 0
        .assert HALF <= 255

; registers: r0 C (kept for the outbox), r1 address row / column parity,
; r2 D1:D0, r3 D3:D2, r4 row counter, r5 bit counter or command bits,
; r6 row parity (1 = even so far), r7 FC counter.

start:  ldi   r1, HALF
        sett  r1
        ldw   r7, LEADIN

; ---- wait for a command's bytes, field on, one poll per FC
wc:     call  fc
        popnb r0
        bcc   wc
        cmpi  r0, 2
        bne   wd0
wa:     call  fc
        popnb r6
        bcc   wa
wd0:    call  fc
        popnb r2
        bcc   wd0
wd1:    call  fc
        popnb r3
        bcc   wd1
wd2:    call  fc
        popnb r4
        bcc   wd2
wd3:    call  fc
        popnb r5
        bcc   wd3
wz:     cmpi  r7, 0                     ; the rest of the lead-in / spacing
        beq   go
        call  fc
        bra   wz

; ---- build the rows; this runs inside the FFS gap (the pin is low)
go:     mov   r1, r2                    ; column parity = D0 ^ D1 ^ D2 ^ D3
        xor   r1, r3
        xor   r1, r4
        xor   r1, r5
        swap  r3
        or    r2, r3                    ; r2 = D1:D0
        swap  r5
        or    r4, r5
        mov   r3, r4                    ; r3 = D3:D2
        cmpi  r0, 2
        bne   g1
        swap  r1                        ; r1 = col << 6 | A: A0..A3, 0, 0, col
        shr   r1
        shr   r1
        andi  r6, 15
        or    r1, r6
g1:     mov   r5, r0                    ; r5 = C << 13: SHL gives cc0, cc1, cc2
        swap  r5
        shl   r5
        shl   r5
        shl   r5
        shl   r5
        shl   r5
        ldi   r6, 1
        waitd FFS2                      ; first field stop: 60 FC
        clc
        call  emit                      ; the 0 after the FFS
        ldi   r4, 3
cb:     shl   r5
        call  emit
        djnz  r4, cb
        cmpi  r6, 1                     ; C = 1 iff odd so far
        call  emit
        cmpi  r0, 2
        bne   dat
        ldi   r4, 6
ab:     shr   r1                        ; A0..A3, 0, 0
        call  emit
        djnz  r4, ab
        cmpi  r6, 1
        call  emit
dat:    ldi   r4, 4
drow:   ldi   r5, 8
dbit:   shr   r3
        rcr   r2
        call  emit
        djnz  r5, dbit
        cmpi  r6, 1
        call  emit
        djnz  r4, drow
        ldi   r4, 8
pcb:    shr   r1                        ; PC0..PC7
        call  emit
        djnz  r4, pcb
        clc
        call  emit                      ; final 0 (ends with its gap)
        call  fc                        ; the last gap has ended
        pushnb r0
        ldw   r7, AFTER
        jmp   wc

; ---- one FC of field; counts r7 down to 0 (stops at 0)
fc:     waitd 1
        set   ANT
        cmpi  r7, 0
        beq   fc1
        dec   r7
fc1:    waitd 1
        clr   ANT
        ret

; ---- one bit on the air, C = the bit: 1 = 32 FC of field,
; 0 = 18 FC of field and a 16 FC gap. A 1 toggles r6 (row parity).
emit:   waitd 1
        set   ANT
        ldi   r7, 17
        bcc   e0
        ldi   r7, 31
        xori  r6, 1
e0:     waitd 1
        clr   ANT
el:     waitd 1
        set   ANT
        waitd 1
        clr   ANT
        djnz  r7, el
        bcs   ed
        waitd GAP2
ed:     ret
