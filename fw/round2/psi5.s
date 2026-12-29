; psi5.s: a PSI5 sensor (V2.1, mode "P", 125 kbit/s, synchronous) that answers
; the ECU's "tooth gap" commands.
;
; After every sync pulse the sensor sends one Manchester frame in its time
; slot: S1 S2 = 0 0, k data bits (LSB first), then even parity or the 3-bit
; CRC. The frame carries the host's next payload, Sensor Ready (0x1E7) when
; the inbox is empty, or the response to a command. The ECU sends commands by
; leaving pulses out; the sensor checks and carries them out, answers in the
; next 2 or 3 frames, and reports each one it answered to the host.
;
; Pins
;   ui3 (11)  in   supply comparator, 1 during a sync pulse
;   uo5 (21)  out  1 = the higher current; 0 whenever no frame is being sent
;   used between the threads, driven but of no meaning outside:
;   uio0-7    this sensor's address (once), the code thread 0 sends next
;             (0 = none: a data frame), and the bytes of a report
;   uo2, uo3  strobe (thread 1) and ready (thread 0) of the report bytes;
;             uo2 also tells a thread at word 0 that it is thread 1
;   uo4, uo6, uo7  thread 1's flags: sync bit error, write, long format
;
; Host interface (thread 0; thread 0 starts thread 1, whose FIFOs are unused)
;   inbox   addr (1-6); k (10-28) | 0x80 for the CRC; NS low, NS high (0.5 us
;           units, 93-700); then payloads of 4 bytes, low byte first
;   outbox  3 bytes a command answered, when its last bit has been received:
;           A | F << 3 | 0x40 if it was in error; X; D (0, 0 if short)
;
; Threads
;   T0  waits for a pulse (or a report byte), builds the frame and sends it on
;       a timer tick of half a bit, 4 us, started by the pulse. S1 begins
;       NS - 0.5 us to NS + 3.0 us (and the detection, below 1.5 us at 10 MHz)
;       after the rising edge.
;   T1  times the pulses: a period without one is a deadline that passes,
;       748 us after the last pulse and then every 500 us, so a period of 495
;       to 505 us and 13 missing pulses in a row are told apart without
;       measuring the period. It decodes the commands, holds registers 0 and
;       1 and queues the response codes.
;   Start condition, in the words of the code: a pulse after 6 or more missing
;   ones, or after exactly one missing one that ended 31 or more pulses, may be
;   the 1 of 0 1 0. The A and F that follow are dropped again if the next two
;   bits were not 0 1. 5 missing pulses inside a command break it off.
;
; Limits: start it from reset, thread 0 only. CLK_HZ a multiple of 500 kHz
; for exact bits, at most 63.75 MHz (half a bit in 8 bits) and at least 10 MHz.
; NS as TASK.md gives it: at least 93, and at 10 MHz at least 372. The host
; must read the outbox: thread 0 waits for room in it.
;
; Facts (TASK.md): KR31.1, .2, .3, .4, .7-.11, .13-.17, .19-.33, .35-.37,
; .39, .40 (unverified there: RD1 and RD2 = 0x210 + n), .41.

.equ CLK_HZ, 60000000

.equ SYNC,  11                  ; ui3
.equ OUT,   21                  ; uo5
.equ STB,   18                  ; uo2: T1 has put a report byte on uio
.equ RDY,   19                  ; uo3: T0 is between frames
.equ SERR,  20                  ; uo4: a sync bit after F was 0
.equ WR,    22                  ; uo6: F0, a write (long and xlong)
.equ LONG,  23                  ; uo7: F1, X has two bits

.equ CODE,  0x190               ; a code is handed over on uio less this: RC and
                                ; Sensor Ready 0x51, 0x52, 0x57; RD 0x80 + value
.equ HALF,  CLK_HZ / 250000     ; half a bit, 4 us: the tick of both threads
.assert HALF <= 255, "CLK_HZ above 63.75 MHz"
.assert HALF >= 40, "CLK_HZ below 10 MHz"

; ---------------------------------------------------------------- thread 0
; r4 check polynomial, r6 k + 2, r7 ticks to wait; r0-r3, r5 for the frame

        bp1   STB, t1           ; thread 1 starts at word 0 too
        pop   r0                ; addr
        ldi   r7, 0xFF
        outoe r7
        outb  r0                ; handed to thread 1
        set   STB
        start
        pop   r6
        cmpi  r6, 0x80
        ldi   r4, 1             ; parity: x + 1
        bcs   par
        ldi   r4, 6             ; CRC: x^3 + x + 1, C2 in bit 0
par:    andi  r6, 31
        addi  r6, 2             ; S1, S2 and the k data bits
        pop   r7
        pop   r0
        swap  r0
        or    r7, r0            ; NS
        addi  r7, 6 - 88        ; S1 begins at tick (NS + 6) / 8, 11 of them
        shr   r7                ; are waited for elsewhere
        shr   r7
        shr   r7
        jmp   idle

; ---------------------------------------------------------------- thread 1
; r0 periods without a pulse since the last one (so r0 = 0: the bit is a 1)
; r1 addr; from F2 on also (A | F << 3) << 8, and 0x80 if long or xlong
; r2, r3 in a command: D:X and the CRC; else the queue of response codes, r3
;    first, then the low and the high byte of r2
; r4 0 = no command, else its bits left: 140 at the 1 of the start bits, 137 at
;    A0, 74 (short), 18 (long) or 26 (xlong) at the sync bit after F2; a sync
;    bit is where r4 mod 4 = 2
; r5 pulses in a row, at most 31
; r6 registers 1:0        r7 scratch

t1:     clr   STB
        inb   r1                ; addr
        wt1   SYNC              ; the first pulse

beat:   ldi   r7, HALF          ; ---- a pulse
        sett  r7
        setd  187
        cmpi  r4, 0
        bne   gap               ; in a command: the code on uio stays 0
        outb  r3                ; the next response code, 0 = none
        mov   r3, r2
        swap  r2
        ldih  r2, 0
gap:    cmpi  r0, 1
        bcs   gap0              ; no period missing
        beq   gap1
        cmpi  r0, 6
        bra   gap6
gap1:   cmpi  r5, 31
gap6:   bcs   gapn
        ldi   r4, 140           ; this may be the 1 of the start bits 0 1 0
        ldi   r3, 6             ; the CRC is 111 after the 1 and the 0
        clr   SERR
gapn:   ldi   r5, 0
gap0:   cmpi  r5, 31
        bcc   one
        inc   r5
one:    ldi   r0, 0
next:   cmpi  r4, 0
        bne   bit

wait:   wt0   SYNC
        wt1t  SYNC
        bcc   beat
        setd  125               ; ---- a period without a pulse
        inc   r0
        cmpi  r0, 5
        bcs   next
drop:   ldi   r3, 0             ; 5 are not inside a command: broken off
        ldi   r2, 0
fin:    ldi   r4, 0
        bra   wait

; one bit of a command; it is a 1 if r0 = 0
bit:    cmpi  r0, 1             ; C = the bit
        mov   r7, r4
        andi  r7, 3
        xori  r7, 2
        beq   sync
        rcl   r3                ; CRC over the data and the CRC sent: 0 if good
        cmpi  r3, 8
        bcs   bit1
        xori  r3, 0x0B
bit1:   cmpi  r4, 5
        bcs   bit2              ; a CRC bit
        cmpi  r0, 1
        rcr   r2
bit2:   dec   r4
        beq   endl
        cmpi  r4, 70
        beq   ends
        cmpi  r4, 130
        bne   wait

        mov   r7, r2            ; ---- A and F are complete
        swap  r7                ; above the start bits 1 and 0
        shr   r7
        shr   r7                ; A | F << 3
        bcs   drop              ; it was 0 1 1
        bp1   SERR, drop
        andi  r1, 7
        swap  r7
        or    r1, r7
        swap  r7
        ldi   r4, 74
        andi  r7, 7
        cmpi  r7, 7
        beq   ends
        xor   r7, r1
        andi  r7, 7
        bne   drop              ; for another sensor
        shl   r2                ; F2
        bcs   ends
        ldi   r4, 18
        shl   r2                ; F1
        wrc   LONG
        bcs   long
        ldi   r4, 26
long:   shl   r2                ; F0
        wrc   WR
        ori   r1, 0x80          ; not short
ends:   ldi   r2, 0             ; at F2, and X and D of a short command
        cmpi  r4, 70
        bne   wait

endl:   mov   r7, r1            ; ---- the command is complete
        swap  r7
        andi  r7, 0x3F          ; A | F << 3
        mov   r4, r2
        bp0   LONG, endx
        shl   r4                ; X is in bits 7:6
        shl   r4
        swap  r4
        andi  r4, 3
endx:   andi  r4, 0xFF          ; X
        cmpi  r3, 0             ; r3 = the error
        ldi   r3, 1
        bp1   SERR, report
        ldi   r3, 2
        bne   report            ; the CRC
        cmpi  r7, 7
        beq   good              ; Run
        mov   r3, r7
        inc   r3
        andi  r3, 7
        ldi   r3, 4
        beq   report            ; A = 7 and F not 0
        cmpi  r7, 5 * 8
        bcc   report            ; F = 5, 6, 7
        ldi   r3, 5
        cmpi  r4, 4
        bcc   report            ; X above 3
        ldi   r3, 6
        cmpi  r4, 2
        bcs   good
        bp1   WR, report        ; registers 2 and 3 are fixed
good:   ldi   r3, 0
        cmpi  r7, 4 * 8
        bcs   report
        ldi   r6, 0             ; clear

report: cmpi  r3, 1             ; C = 1: o.K.; kept until "bcs exec"
        bcs   rep1
        ori   r7, 0x40
rep1:   call  put
        mov   r7, r4
        call  put
        swap  r2
        mov   r7, r2
        call  put
        mov   r7, r1
        andi  r7, 0x80          ; 0 and Z = 1: a short command
        bcs   exec
        mov   r2, r3            ; ---- the value sent is the error's number
        ldi   r3, 0x1E2 - CODE
        bra   value
exec:   ldi   r3, 0x1E1 - CODE  ; ---- carry it out: r2 = D, then the value
        beq   value             ; Run, clear: 0
        cmpi  r4, 1
        bne   reg0
        swap  r6                ; register X in the low byte (X < 2)
reg0:   bp0   WR, read
        xor   r2, r6
        andi  r2, 0xFF
        xor   r6, r2
read:   mov   r2, r6
        cmpi  r4, 1
        bne   reg1
        swap  r6
reg1:   andi  r2, 0xFF
        cmpi  r4, 2
        bcs   value
        ldi   r2, 0x4B
        beq   value
        ldi   r2, 0x06

value:  mov   r4, r2            ; ---- the queue: r3 = RC, r2 = RD2:RD1
        andi  r4, 15
        ori   r4, 0x210 - CODE
        shr   r2                ; bits 7:4; 0 for a short command
        shr   r2
        shr   r2
        shr   r2
        or    r2, r7            ; 0x80 = 0x210 - CODE, or nothing: no RD2
        swap  r2
        or    r2, r4
        jmp   fin

sync:   bcs   bit2
        set   SERR
        bra   bit2

put:    wt1   RDY               ; hand r7 to thread 0; C is kept
        outb  r7
        set   STB
        wt0   RDY
        clr   STB
        ret

; ---------------------------------------------------------------- thread 0, the frames

byte:   inb   r0                ; a report byte from thread 1
        push  r0
        clr   RDY
        wt0   STB
idle:   set   RDY
poll:   bp1   STB, byte
        bp0   SYNC, poll

        ldi   r2, HALF          ; ---- a pulse
        sett  r2
        clr   RDY
        waitd 4                 ; by now thread 1 has put its code on uio
        inb   r0
        bne   code
        ldi   r0, 0x1E7 - CODE  ; Sensor Ready
        bfe   code
        ldi   r5, 2
load:   mov   r0, r1            ; the next payload
        pop   r1
        pop   r2
        swap  r2
        or    r1, r2
        djnz  r5, load
        ldi   r5, 3
        bra   shift
code:   ldih  r0, 2             ; the code is uio + CODE
        addi  r0, CODE - 0x200  ; (r1 = 0: the last frame was shifted out)
        mov   r5, r6
        addi  r5, -9            ; up to the top ten bits: by k - 8
        bra   shift
sh:     shl   r0
        rcl   r1
shift:  djnz  r5, sh            ; bound 20
        ldi   r3, 5             ; check register: the CRC's 111 after S1 and S2,
                                ; and an even number of ones for the parity
        waitd 6                 ; timing: the host keeps payloads whole in the inbox
        mov   r2, r7
tick:   waitd 1
        djnz  r2, tick
        mov   r5, r6
        call  send              ; S1, S2, data
        mov   r0, r3
        mov   r5, r4
        inc   r5
        shr   r5                ; 1 parity bit or 3 CRC bits
        call  send
        waitd 1
        clr   OUT
        bra   idle

; send r5 bits of r1:r0, LSB first, and run them through the check register
send:   waitd 1
        outr  OUT, r0           ; first half: the bit
        mov   r2, r0
        xor   r2, r3
        shr   r3
        shr   r2                ; C = the bit xor the register's last
        bcc   send1
        xor   r3, r4
send1:  mov   r2, r0
        not   r2
        shr   r1
        rcr   r0
        waitd 1
        outr  OUT, r2           ; second half: its complement
        djnz  r5, send
        ret
