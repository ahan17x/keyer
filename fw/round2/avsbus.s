; avsbus.s: Keyer as an AVSBus target (PMBus Part III, 3-wire mode)
;
; A voltage regulator with one rail. The controller owns the clock; Keyer
; receives 32-bit sub-frames on AVS_CData, checks the CRC, does or refuses
; the command, and answers in the 32 clocks after it while it receives the
; next one. A sub-frame that starts on an idle bus is met by the Status
; Response Frame in the same 32 clocks.
;
; Pins
;   ui3  (11)  AVS_Clock  in, low when suspended
;   ui4  (12)  AVS_CData  in, 1 when idle; read just after the falling edge
;   uio4 (4)   AVS_TData  out, push-pull; written just after the rising edge
;   uo2..uo6              internal flags between and inside the two threads
;                         (leave unconnected): AL, FIRST, RXN, TXC, GOOD
;
; Host interface (thread 0; the host starts thread 0 only, at word 0)
;   inbox   status word W, high byte first, taken while the clock is low (one
;           may be there at reset). A word with StatusAlert = 1 pulls
;           AVS_TData to 0 until the next sub-frame has started.
;   outbox  per write that is done: Type << 4 | Select, Data high, Data low.
;           The host has to empty it: it holds five writes.
;
; Registers at reset: voltage 900 mV (limits 600 to 1500), transition rate
; 0x0A0A, W 0x8400, version 0x0001.
;
; Threads
;   T0  protocol: one CALL tick per clock. r0 r1 receive shift register,
;       r2 transmit shift register (ones are shifted in), r3 scratch,
;       r4 = ones in a row << 8 | clocks into this 32-clock slot,
;       r5 = W, r6 = voltage, r7 = transition rate.
;   T1  CRC-3 of both data lines, one step per falling edge. TXC is the next
;       CRC bit to send, GOOD is 1 when the received remainder is 0.
;
; Size: 238 words at every clock, so any tile will do.
;
; Limits
;   - No timer is used: every action follows a clock edge, so any clock
;     slower than the shortest one works. The longest work after a falling
;     edge has to end 15 % of tp after the next rising edge: CLK_HZ of
;     50 MHz or more for the 8 us clock (asserted below).
;   - The host's word may come only while the clock is suspended.
;   - Cmd 01 (write and hold) and Group 1 are refused; no bus timeout.
;
; TASK.md facts relied on: KR9.2, 3, 4 to 8, 9 to 22, 24, 25, 28, 29, 31 to
; 41, 43, 45 to 47, 49, 50; the values and the host interface are the
; sheet's own ("device").

.equ CLK_HZ, 60000000

.equ TP_NS,    8000                     ; shortest clock period (KR9.45)
.equ LOW_CYC,  CLK_HZ / 1000 * TP_NS / 1000 * 30 / 100 / 1000  ; shortest low time (KR9.6)
.equ WORK_MAX, 59                       ; slots, longest path from fall to tick
.assert LOW_CYC >= 2 * WORK_MAX, "CLK_HZ too low for an 8 us AVS_Clock"

.equ CLK,   ui3
.equ CD,    ui4
.equ TD,    uio4
.equ AL,    uo2                         ; 0: an alert holds AVS_TData low
.equ FIRST, uo3                         ; 1: the next clock can be the first of a slot
.equ RXN,   uo4                         ; 0: a sub-frame is received in this slot
.equ TXC,   uo5                         ; T1: next CRC bit to send
.equ GOOD,  uo6                         ; T1: receive remainder is 000

.equ V_RST,  900
.equ V_MIN,  600
.equ V_MAX,  1500
.equ T_RST,  0x0A0A
.equ W_RST,  0x8400
.equ W_AL,   0x78FF                     ; W bits that make StatusAlert
.equ W_PUB,  0xF8FF                     ; W bits the controller reads and clears
.equ W_CTL,  0x0400                     ; AVS_Control
.equ NONE,   0xAA                       ; a "Type, Select" that has no read data
.equ RESYNC, 34                         ; ones in a row

; ---- both threads start here
        rds   r0
        andi  r0, 0x40
        bne   crc
        set   TD                        ; the pull-up's level, then drive it
        oen   TD
        set   AL
        set   FIRST
        ldw   r5, W_RST
        ldw   r6, V_RST
        ldw   r7, T_RST
        start
        bra   quiet

; ---- thread 1: CRC of AVS_CData in r0, of AVS_TData in r1, x^3 + x + 1,
; ---- bit-reversed: the bit that leaves next is bit 0
crc:    wt1   CLK
        bp0   FIRST, crc1
        ldi   r0, 0
        ldi   r1, 0
crc1:   wt0   CLK
        inr   r3, CD
        xor   r0, r3
        shr   r0
        bcc   crc2
        xori  r0, 6
crc2:   inr   r3, TD
        xor   r1, r3
        shr   r1
        bcc   crc3
        xori  r1, 6
crc3:   outr  TXC, r1
        cmpi  r0, 1                     ; C = 1 when r0 = 0
        wrc   GOOD
        bra   crc

; ---- idle bus: no reply is being sent
quiet:  ldw   r2, 0xFFFF
idle:   ldi   r4, 0
        set   FIRST
        call  tick
        bcs   idle
        ; start bit: the Status Response Frame, prefix 11, or 00 for an alert
        bp1   AL, noal
        ldi   r2, 0
        set   AL                        ; the alert is over
noal:   ldi   r1, NONE
        bra   first                     ; C = 0

; ---- a reply starts: r2 = Ack in bits 15:14, r1 = Type, Select of a good
; ---- read or NONE, clock count 0
rep:    call  tick
first:  wrc   RXN                       ; 0 on the first clock: a sub-frame too
        bra   shift

loop:   call  tick
shift:  rcl   r0
        rcl   r1
join:   clr   FIRST
        mov   r3, r4
        swap  r3
        andi  r3, 0xFF
        cmpi  r3, RESYNC
        beq   quiet                     ; 34 ones: drop the reply
        mov   r3, r4
        andi  r3, 0xFF
        cmpi  r3, 1
        beq   stat
        cmpi  r3, 8
        beq   data
        cmpi  r3, 29
        bcs   loop
        beq   decode
        cmpi  r3, 32
        beq   end
crcb:   ldi   r2, 0                     ; clocks 30 to 32 send the CRC
        bp0   TXC, last
        ldih  r2, 0x80
last:   call  tick                      ; r1, r0 keep the first 29 bits
        bra   join

; ---- after clock 29: r1 = x, 01, Cmd, Group, Type, Select; r0 = Data.
; ---- r1[15:8] becomes 0x00 write, 0x20 read, 0x40 no control, 0xC0 refused
decode: bp1   RXN, crcb
        mov   r3, r1
        ldih  r1, 0
        swap  r3
        andi  r3, 7
        beq   dwr
        cmpi  r3, 6
        bne   refuse
        mov   r3, r1
        beq   rdok
        cmpi  r1, 0x10
        beq   rdok
        cmpi  r1, 0xE0
        beq   rdok
        cmpi  r1, 0xEF
        beq   rdok
        cmpi  r1, 0xFF
        beq   rdok
refuse: ldih  r1, 0xC0
        bra   crcb
rdok:   ldih  r1, 0x20
        bra   crcb
dwr:    mov   r3, r1
        andi  r3, 0x0F
        beq   dsel
        cmpi  r3, 0x0F
        bne   refuse
dsel:   mov   r3, r1
        andi  r3, 0xF0
        beq   dlim
        cmpi  r3, 0x10
        beq   dctl
        cmpi  r3, 0x40
        beq   dctl
        cmpi  r3, 0xE0
        beq   dctl
        bra   refuse
dlim:   ldw   r3, V_MIN
        cmp   r0, r3
        bcs   refuse
        ldw   r3, V_MAX + 1
        cmp   r0, r3
        bcc   refuse
dctl:   ldw   r3, W_CTL
        tst   r3, r5
        bne   crcb
        ldih  r1, 0x40
        bra   crcb

; ---- after clock 1: r2 = second prefix bit, 0, Status (5), ones
stat:   shl   r2                        ; C = second prefix bit, kept below
        mov   r2, r5
        swap  r2
        andi  r2, 0x87                  ; VDone at 7, Control, Stts1, Stts2
        ldw   r3, W_AL
        tst   r3, r5
        beq   st1
        ori   r2, 0x08
st1:    mov   r3, r2
        andi  r3, 0x80
        beq   st2
        xori  r2, 0x90                  ; VDone to bit 4
st2:    bcc   st3
        ori   r2, 0x40
st3:    swap  r2
        ori   r2, 0xFF
        setc
        rcl   r2
        bra   loop

; ---- after clock 8: read data, chosen by the last command (now in r1[15:8])
data:   mov   r3, r1
        swap  r3
        andi  r3, 0xFF
        beq   dvolt
        cmpi  r3, 0x10
        beq   drate
        cmpi  r3, 0xE0
        bcs   loop                      ; NONE: ones go on
        cmpi  r3, 0xFF
        beq   dver
        ldw   r2, W_PUB
        and   r2, r5
        bra   loop
dver:   ldi   r2, 1
        bra   loop
dvolt:  mov   r2, r6
        bra   loop
drate:  mov   r2, r7
        bra   loop

; ---- after clock 32
end:    set   FIRST
        bp0   RXN, got
        jmp   quiet                     ; the reply is out, nothing came in
got:    bp1   GOOD, good
        ldih  r1, 0x80                  ; bad CRC; the ones in a row go on
        swap  r4
        andi  r4, 0xFF
        swap  r4
        bra   none
good:   ldi   r4, 0
        mov   r3, r1
        swap  r3
        andi  r3, 0xFF
        beq   write
        cmpi  r3, 0x20
        bne   none
        mov   r2, r1                    ; Ack 00, r1 names the data
        jmp   rep
write:  push  r1
        swap  r0
        push  r0
        swap  r0
        push  r0
        mov   r3, r1
        andi  r3, 0xF0
        beq   wvolt
        cmpi  r3, 0x10
        beq   wrate
        cmpi  r3, 0x40
        beq   wrst
        ldw   r3, W_PUB                 ; status: a 1 clears its bit
        and   r3, r0
        not   r3
        and   r5, r3
        bra   none
wrate:  mov   r7, r0
        bra   none
wrst:   ldw   r0, V_RST
wvolt:  mov   r6, r0
        shl   r5                        ; VDone = 0
        shr   r5
none:   mov   r2, r1
        ldi   r1, NONE
        jmp   rep

; ---- the host's status word
host:   pop   r5
        swap  r5
        pop   r3
        or    r5, r3
        ldw   r3, W_AL
        tst   r3, r5
        beq   tick
        clr   AL
        clr   TD
; ---- one clock: sends r2[15], counts, returns the bit received in C
tick:   bfne  host
        bp0   CLK, tick
        setc
        rcl   r2
        bp1   AL, tk1
        clc
tk1:    wrc   TD
        inc   r4
        wt0   CLK
        rdc   CD
        bcc   tk0
        swap  r4
        inc   r4
        swap  r4
        setc
        ret
tk0:    ldih  r4, 0
        ret
