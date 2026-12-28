; iebus.s: one slave unit on NEC's IEBus, mode 1 (39 us a bit), thread 0 only.
;
; What it does
;   Receives ordinary and broadcast frames, checks parity, acknowledges field
;   by field inside the master's bits, answers the reads of data, status and
;   lock address, repeats a byte the master refuses, keeps the lock and what
;   is left of a message from frame to frame, and drops frames that break off.
;
; Pins
;   uio4 (pin 4): the bus, open drain, 0 = low = somebody drives. No other pin
;   is used; an outside transceiver makes the differential levels.
;
; Host interface (thread 0, start at word 0)
;   Inbox: own address, high 4 bits (0..E) then low 8. Then messages to read:
;   a length byte (00 = 256) and that many bytes, at any time the line rests.
;   Outbox (hex; a b = master address 12 bits and control, l = length field):
;     write      04 a b l, 0D x per byte taken, 06 all through / 07 not
;     broadcast  08 a b l, 0D x per byte taken, 0A all through / 0B not
;     read 3, 7  00 (control acknowledged), 02 all acknowledged / 03 not
;   04 and 08 follow the A bit of the length field, 0D x the A bit of the byte.
;
; Timing (1 us ticks from CLK_HZ, restarted at every fall of the line)
;   sample 26 us after the fall; a 0 of ours pulls low within 13 cycles of the
;   fall and releases 33 us (and up to 10 cycles) after it; no fall for 50 us:
;   the frame broke off; a low of 160 us is a start bit.
;
; Limits
;   CLK_HZ from 20 MHz (2.3 us are left there between the work after one bit
;   and the earliest next fall), a whole number of MHz. The host must empty
;   the outbox and keep the inbox filled while a message is being read. A low
;   of 36 to 160 us, glitches and collisions are not handled. Broadcasts with
;   a read control are ignored.
;
; TASK.md facts relied on: KR6.1, KR6.3, KR6.5 to KR6.26 as cited there (the
;   bit widths, KR6.23, KR6.24 and KR6.26, are unverified there).
;
; Registers
;   r0 r1 r2  scratch (rx: bits, parity, temporary; ack and tx keep r1)
;   r3  this frame: 15:8 minus the bytes to come (write), 7:3 data fields
;       used, 2:0 read 0, write 2, broadcast 4, +1 once the start code is out
;       (then (r3 & 7) * 2 is the good end code)
;   r4  master address << 4 | control (6 is kept as 2)
;   r5  own address << 1 | message begun (r7 valid)
;   r6  lock owner << 4 | locked << 2 (other low bits: anything)
;   r7  message being read: byte to send << 8 | bytes left (0 = 256)

.equ CLK_HZ, 60000000
.equ TICK, CLK_HZ / 1000000             ; cycles in 1 us
.assert CLK_HZ % 1000000 == 0, "CLK_HZ must be a whole number of MHz"
.assert TICK >= 20, "CLK_HZ must be at least 20 MHz"
.assert TICK <= 255, "CLK_HZ must be at most 255 MHz"

.equ BUS, uio4
.equ T_START, 160                       ; a low this long is a start bit
.equ T_SAMPLE, 26                       ; a 1 is high from 22, a 0 low to 31
.equ T_REL, 33                          ; end of a 0 of ours
.equ T_GONE, 50                         ; no fall by then: the master stopped

        od    BUS                       ; releases it too
        pop   r5
        swap  r5
        pop   r0
        or    r5, r0
        shl   r5
        ldi   r6, 0

; ---- the next start bit, then the fields of a frame up to the control
hunt:   ldi   r2, TICK
        wt0   BUS
        sett  r2
        setd  T_START
        wt1t  BUS
        bcc   hunt                      ; an ordinary bit
        wt1   BUS
        setd  T_GONE

        call  bit                       ; B
        ldi   r3, 2
        bne   ma
        ldi   r3, 4
ma:     ldi   r0, 0x08                  ; master address, P
        call  rx
        bne   hunt
        shr   r0
        mov   r4, r0
        ldi   r0, 0x08                  ; slave address, P
        call  rx
        bne   hunt
        cmpi  r3, 4
        bne   single
        ldi   r1, 0xFE                  ; FFF, P = 0
        ldih  r1, 0x1F
        cmp   r0, r1
        beq   mine
        xor   r0, r5
        swap  r0
        andi  r0, 0x1E                  ; the high 4 bits
        bra   match
single: xor   r0, r5
match:  cmpi  r0, 2                     ; P and "begun" may differ
        bcc   hunt
mine:   call  ack

        ldi   r0, 0                     ; control, P
        ldih  r0, 0x08
        call  rx
        bne   hunt
        shl   r4
        shl   r4
        shl   r4
        shl   r4
        shr   r0
        beq   one                       ; 0: always
        or    r4, r0
        mov   r1, r6
        andi  r1, 4
        beq   free
        mov   r1, r0                    ; locked: 4 and 5 for any master,
        andi  r1, 0x0E
        cmpi  r1, 4
        beq   one
        mov   r1, r4                    ; the rest for the owner
        xor   r1, r6
        cmpi  r1, 16
        bcc   hunt
free:   mov   r1, r0
        andi  r1, 2
        beq   hunt                      ; 1, 8, 9, C, D; 4 and 5 if not locked
        cmpi  r0, 8
        bcc   write                     ; A, B, E, F
        cmpi  r0, 6
        beq   six
        shr   r0
        bcc   hunt                      ; 2

; ---- 3, 7: a message, begun or new
        mov   r1, r5
        shr   r1
        bcs   begun
        bfe   hunt                      ; none waits
        pop   r7
        pop   r0
        swap  r0
        or    r7, r0
        ori   r5, 1
begun:  mov   r0, r7
        bra   rlen
six:    xori  r4, 4                     ; 6 -> 2
one:    ldi   r0, 1                     ; status, lock address: one byte
rlen:   cmpi  r3, 4
        beq   hunt                      ; a broadcast read
        ldi   r3, 0
        call  par                       ; before the A bit: no time after it
        mov   r1, r0
        call  ack
        mov   r0, r4
        andi  r0, 3
        cmpi  r0, 3
        bne   rlen1
        push  r3                        ; 00
        ori   r3, 1
rlen1:  mov   r0, r1
        call  tx
        call  bit
        bne   broke                     ; length refused
        bra   rbyte

; ---- a data field is through, more bytes to come
field:  addi  r3, 8
        mov   r1, r3
        andi  r1, 0xF8
        beq   limit                     ; it was the 32nd
        mov   r1, r3
        andi  r1, 6
        bne   wbyte

rbyte:  mov   r1, r3
        shr   r1
        bcc   rstat
        mov   r0, r7                    ; the message's byte
        swap  r0
        bra   rsend
rstat:  mov   r0, r4
        andi  r0, 4
        bne   rlock
        mov   r0, r6                    ; 0101 0L0M
        andi  r0, 4
        ori   r0, 0x50
        bfne  rwait
        mov   r1, r5
        shr   r1
        bcc   rsend
rwait:  ori   r0, 1
        bra   rsend
rlock:  mov   r0, r6
        mov   r1, r4
        shr   r1
        bcc   rlow                      ; 4: owner 7:0
        swap  r0                        ; 5: owner 11:8
        andi  r0, 0xFF
rlow:   shr   r0
        shr   r0
        shr   r0
        shr   r0
rsend:  call  par
        call  tx
        call  bit
        bne   field                     ; A = 1: the same byte again
        mov   r1, r3
        shr   r1
        bcc   done
        dec   r7
        andi  r7, 0xFF
        beq   rlast
        pop   r0
        swap  r0
        or    r7, r0
        bra   field
rlast:  xori  r5, 1                     ; message used up

; ---- frame ends. r1: 0 all through, 4 the 32 fields are used, 1 other
done:   ldi   r1, 0
        bra   lock
limit:  mov   r1, r3
        shr   r1
        bcc   quiet                     ; 6 never locks
        ldi   r1, 4
lock:   mov   r0, r3
        andi  r0, 4                     ; broadcasts change nothing
        or    r0, r4
        andi  r0, 6
        cmpi  r0, 2                     ; 3, A, B and 6 (kept as 2)
        bne   code
        mov   r6, r4                    ; bit 2 of r4 is 0 here
        or    r6, r1
        bra   code
broke:  ldi   r1, 1
code:   mov   r0, r3
        shr   r0
        bcc   quiet                     ; no start code, no end code
        andi  r3, 7
        neg   r1                        ; C = not all through
        rcl   r3
        push  r3
quiet:  jmp   hunt

; ---- A, B, E, F: the master writes
write:  call  ack
        ldi   r0, 0x80                  ; length, P
        call  rx
        bne   quiet                     ; refused by silence
        shr   r0
        mov   r1, r0
        call  ack
        mov   r0, r3
        shl   r0
        push  r0                        ; 04 or 08
        mov   r0, r4
        swap  r0
        push  r0
        push  r4
        push  r1
        swap  r1
        sub   r3, r1                    ; 15:8 = -length
        ori   r3, 1
wbyte:  ldi   r0, 0x80                  ; data, P
        call  rx
        bne   wbad
        shr   r0
        mov   r1, r0
        call  ack
        ldi   r0, 0x0D
        push  r0
        push  r1
        ldi   r0, 0
        ldih  r0, 1
        add   r3, r0
        bcs   done                      ; that was the last byte
        bra   field
wbad:   mov   r0, r3
        andi  r0, 4
        bne   broke                     ; a broadcast ends here
        call  nak                       ; r0 is 0
        bra   field

; ---- rx: a field into r0, sentinel 1 << (16 - bits) in r0 on entry.
;      Returns r0 = bits, Z = 1 if their number of ones is even.
;      bit: the same for one bit (Z = 1: it is 0).
bit:    ldi   r0, 0
        ldih  r0, 0x80
rx:     ldi   r1, 0
rx1:    ldi   r2, TICK
        wtft  BUS
        bcs   broke
        sett  r2
        waitd T_SAMPLE
        setd  T_GONE - T_SAMPLE
        inr   r2, BUS
        shl   r0                        ; C = the sentinel
        or    r0, r2
        xor   r1, r2
        bcc   rx1
        ret

; ---- ack: A = 0, or silence in a broadcast. nak (r0 = 0 on entry): A = 1.
;      tx: the bits of r0 from bit 15 down to the last 1, which is not sent.
;      All three keep r1.
ack:    mov   r2, r3
        andi  r2, 4
        ldi   r0, 0
        ldih  r0, 0x40
        beq   tx
nak:    ldih  r0, 0xC0
tx:     ldi   r2, TICK
        wtft  BUS
        bcs   broke
        sett  r2
        shl   r0
        wrc   BUS                       ; open drain: a 1 does nothing
        waitd T_REL
        set   BUS
        setd  T_GONE - T_REL
        mov   r2, r0
        shl   r2
        bne   tx
        ret

; ---- par: low byte of r0 to byte << 8 | even parity << 7 | sentinel, for tx
par:    andi  r0, 0xFF
        mov   r2, r0
        swap  r0
        ori   r0, 0x40
par1:   shr   r2
        bcc   par2
        xori  r0, 0x80                  ; leaves Z = 0: one more round
par2:   bne   par1
        ret
