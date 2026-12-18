; ook_oregon.s - Keyer as an Oregon Scientific v2.1 weather sensor (T2-9).
;
; What it does: thread 0 takes messages from its inbox and sends each one
; twice as the on-off-keyed baseband of a 433.92 MHz transmitter: Manchester
; at 1024 bit/s (half-bit = one timer tick of CLK_HZ/2048 cycles, rounded
; down to an even number so every edge lands on the same slot phase), each
; data bit b sent as the two cells (not b, b), i.e. the halves
; (!b, b, b, !b); a bit v is v in the first half of its cell. A copy is
; 16 preamble ones, the sync nibble 0xA (bits 0,1,0,1), the L payload
; nibbles LSB first, then the checksum (sum of the L nibbles mod 256) low
; nibble then high nibble, LSB first. No post-amble; the line ends low.
; After the last edge of the second copy the checksum byte is pushed to
; the outbox.
;
; Pins: uo5 (pin 21) = RF on (high) / off (low). Idle low, as from reset;
; never raised outside a frame. No other pin is written.
;
; Host interface (thread 0 only; thread 1 is not used):
;   inbox, per message: L (8..20 payload nibbles), then ceil(L/2) bytes;
;     byte k = nibble 2k in bits 3:0, nibble 2k+1 in bits 7:4. For odd L
;     the last byte's bits 7:4 are ignored (not sent, not summed).
;   outbox: one byte per message, its checksum, pushed after the last edge
;     of the second copy.
;
; Timing (in half-bits H = PERIOD cycles):
;   copy 1 grid end -> copy 2 grid start: 21 H, so from the last edge of
;     copy 1 to the first edge of copy 2: 22 H (10.74 ms) or 23 H
;     (11.23 ms) depending on the last bit; inside 10.0..12.5 ms.
;   end of copy 2 -> next message: at least 20 H plus the receive time plus
;     2 H before the first rising edge: at least 22 H (10.74 ms) >= 10 ms.
;   The message waits in registers r0-r4 (80 bits) between the copies.
;
; Limits: L must be 8..20 (not checked). CLK_HZ from about 103 kHz (the
;   per-half-bit work, at most about 25 slots, must fit in PERIOD/2
;   slots) up to 134 MHz (PERIOD must fit 16 bits); stated by .assert.
;   Receiving a message takes about 160 chain rotations (some 3,000
;   cycles) before its first copy starts; nothing sets a deadline there.
;
; TASK.md facts relied on: KT9.2 (polarity), KT9.3 (1024 bit/s),
;   KT9.4 (v2.1 doubling, not b then b), KT9.5 (two copies),
;   KT9.6 (16 preamble ones), KT9.7 (sync 0xA LSB first),
;   KT9.8 (nibbles LSB first), KT9.9 (payload nibble order),
;   KT9.10 (checksum: sum mod 256, low nibble first), KT9.14 (no
;   post-amble), KT9.15 (whole half-bit pulses), KT9.17 (sigrok ook
;   closes a frame after about 5 ms without an edge).
;
; Registers: r0-r4 message chain (r0 bit 0 = first payload bit; nibble 2k
;   is bits 3:0 of byte k, bytes little-endian in r0..r4), r5 = L in
;   bits 4:0, copy flag in bit 7, checksum in bits 15:8; r6 counter or
;   bit source; r7 scratch / output level.

        .equ  CLK_HZ, 60000000
        .equ  PERIOD, (CLK_HZ / 4096) * 2      ; cycles per half-bit, even
        .equ  TX, uo5                          ; pin 21
        .equ  GAP, 20                          ; ticks after the grid end (+1 in emit)

        .assert PERIOD <= 65535, "CLK_HZ too high: half-bit period over 16 bits"
        .assert PERIOD >= 50, "CLK_HZ too low: no time for the per-half-bit work"

; ---------------------------------------------------------------- receive
main:   pop   r5                ; L (bits 15:5 zero: flag clear, checksum 0)
        mov   r6, r5
        inc   r6
        shr   r6                ; r6 = c = ceil(L/2) bytes
rxbyte: pop   r7
        ldih  r7, 1             ; marker bit 8: 8 shifts leave r7 = 1
rxbit:  shr   r7                ; C = next bit, LSB first
        rcr   r4                ; shift the chain right, bit in at r4[15]
        rcr   r3
        rcr   r2
        rcr   r1
        rcr   r0
        cmpi  r7, 1
        bne   rxbit             ; bound 8
        djnz  r6, rxbyte        ; bound 10
        ; the c bytes are the top 8c bits of the chain: rotate right by
        ; 80 - 8c so byte 0 bit 0 is r0 bit 0
        mov   r6, r5
        inc   r6
        shr   r6
        shl   r6
        shl   r6
        shl   r6
        neg   r6
        addi  r6, 80
        call  rotn
        ; checksum: sum the L nibbles while rotating 4L bits
        mov   r6, r5
        shl   r6
        shl   r6                ; r6 = 4L
csum:   mov   r7, r6
        andi  r7, 3
        bne   csrot             ; not on a nibble boundary
        mov   r7, r0
        andi  r7, 0x0F
        swap  r7                ; nibble << 8
        add   r5, r7            ; checksum in r5[15:8], mod 256 by overflow
csrot:  mov   r7, r0            ; rotate the chain right by one bit
        shr   r7
        rcr   r4
        rcr   r3
        rcr   r2
        rcr   r1
        rcr   r0
        dec   r6
        bne   csum              ; bound 80
        call  rest              ; rotate the other 80 - 4L bits back
        ldw   r7, PERIOD
        sett  r7                ; half-bit grid starts here

; ---------------------------------------------------------------- one copy
copy:   ldi   r6, 16            ; preamble: 16 ones
pre:    setc
        call  emit
        djnz  r6, pre
        ldi   r6, 0x1A          ; sync 0,1,0,1 (LSB first) and marker bit 4
sync:   shr   r6
        call  emit
        cmpi  r6, 1
        bne   sync
        mov   r6, r5
        andi  r6, 0x1F
        shl   r6
        shl   r6                ; r6 = 4L payload bits
pay:    mov   r7, r0            ; rotate right by one: C = r0[0], the next bit
        shr   r7
        rcr   r4
        rcr   r3
        rcr   r2
        rcr   r1
        rcr   r0
        call  emit
        dec   r6
        bne   pay
        mov   r6, r5
        swap  r6
        ldih  r6, 1             ; checksum byte with marker bit 8
cks:    shr   r6
        call  emit
        cmpi  r6, 1
        bne   cks
        waitd 1                 ; end of the last half-bit
        clr   TX                ; line low: the copy has ended
        xori  r5, 0x80          ; flip the copy flag
        mov   r7, r5
        andi  r7, 0x80
        bne   gap               ; flag now set: that was copy 1
        mov   r7, r5
        swap  r7
        push  r7                ; copy 2 done: checksum to the host
gap:    call  rest              ; undo the 4L payload rotation
        waitd GAP               ; timing: PUSH waits only on a full outbox; a later gap is still above the 10 ms minimum
        mov   r7, r5
        andi  r7, 0x80
        bne   copy              ; copy 2 of the same message
        jmp   main

; ---------------------------------------------------------------- subroutines
; rest: rotate the chain right by 80 - 4L bits (r6 = count, may be 0).
rest:   mov   r6, r5
        andi  r6, 0x1F
        shl   r6
        shl   r6
        neg   r6
        addi  r6, 80
; rotn: rotate the chain right by r6 bits (0..48). Uses r7.
rotn:   cmpi  r6, 0
        beq   rotx
rotl:   mov   r7, r0
        shr   r7
        rcr   r4
        rcr   r3
        rcr   r2
        rcr   r1
        rcr   r0
        dec   r6
        bne   rotl              ; bound 48
rotx:   ret

; emit: send the data bit in C as four half-bits (!b, b, b, !b), each
; starting on a timer tick. Leaves the last half-bit running. Uses r7.
emit:   ldi   r7, 0
        rcl   r7                ; r7 = b
        xori  r7, 1             ; !b
        waitd 1
        outr  TX, r7            ; half 1: !b
        xori  r7, 1
        waitd 1
        outr  TX, r7            ; half 2: b
        xori  r7, 1
        waitd 1                 ; half 3: b (no change)
        waitd 1
        outr  TX, r7            ; half 4: !b
        ret
