; asi.s - the digital half of an AS-Interface slave IC (standard slave, normal
; address mode). It hears the master's requests as pulses on P and N, checks
; them, answers its own ones as a Manchester-II stream on TX and keeps the
; slave's registers: address (working and stored), ID1, data enable, S0, inputs.
;
; Pins    ui3  P   in   1 during a positive pulse (the stream rises)
;         ui4  N   in   1 during a negative pulse (the stream falls)
;         uio4 TX  out  push-pull, high from the first instruction on, low only
;                       inside an answer
;
; Host    thread 0 only; thread 1 is not used.
;   inbox   byte 0 the stored address, byte 1 IO code * 16 + ID code,
;           byte 2 ID1 * 16 + ID2; then input nibbles (low 4 bits): each
;           Data_Exchange answered takes one, with the inbox empty it repeats
;           the last (0 before the first).
;   outbox  one byte per accepted call: 0x00+d Data_Exchange, 0x10+p
;           Write_Parameter, 0x20+a Address_Assignment, 0x40 Delete_Address,
;           0x50 Reset_Slave and Broadcast, 0x60+c Write_ID_Code_1. It goes out
;           after the answer; a full outbox holds the slave up until it is read.
;
; Receiver. Time is CYC at the start of a pulse, seen within 4 slots. A level
; that falls again within about 0.7 us is a spike and ignored. A pulse belongs
; to a place n * 3 us from -0.94 to +1.55 us: the limits of the sheet (-0.875 to
; +1.5) opened by half the polling step. A request ends when no pulse comes for
; 9.7 us after its end pulse if synchronised, for 21.7 us if not. The answer's
; first fall is 21 to 26 us (synchronised) or 33 to 39 us (not) after the end
; pulse.
; After a good request that gets no answer from here, the answer of another
; slave is skipped without losing the synchronisation if it starts within 57 us.
;
; Limits. Tested at 50 and 60 MHz; the constants allow 43 to 84 MHz (asserts).
; Codes the sheet does not list get no answer, no byte and have no effect.
;
; Facts: KR19.1 .2 .25 line code; .3 .4 telegrams; .5 .27 .28 pins; .6 to .12
; checks; .13 invalid requests; .14 .15 answer and pauses; .16 to .24 and .26
; calls; .31 pulse width.

.equ CLK_HZ, 60000000
.equ KHZ,    CLK_HZ / 1000

.equ P,  11
.equ N,  12
.equ TX, 4

.equ T3,    KHZ * 3 / 1000          ; half a bit, 3 us
.equ EARLY, KHZ * 94 / 100000       ; a pulse may start 0.94 us before its place
.equ WIN,   KHZ * 249 / 100000      ; and the window is 2.49 us long
.equ WIDTH, KHZ * 67 / 400000       ; spike filter: loops of 4 cycles, 0.67 us
; The timer period doubles as the polarity of the last pulse: odd = P, even = N.
; The one cycle does not matter to the timeouts; the answer sets its own period.
.equ PPER,  T3 | 1
.equ NPER,  PPER - 1

.assert NPER >= 128, "CLK_HZ too low: a period must not look like a host byte"
.assert PPER <= 255, "CLK_HZ too high for 8-bit constants"

.equ SYNCH, 0x80                    ; r6 bit 15 (in the high byte)
.equ EN,    0x80                    ; r6 bit 7
.equ S0,    0x40                    ; r6 bit 6

; r0  start of the window of the next mid-bit pulse
; r1  the bits received, then the information, then the answer
; r2  time of a pulse, scratch          r3  polarity (PPER / NPER), scratch
; r4  polarity of the last pulse, then the byte for the host (>= 128: none)
; r5  the last input byte
; r6  synchronised [15], stored address [12:8], EN [7], S0 [6], 0 [5], address [4:0]
; r7  IO code [15:12], ID [11:8], ID1 [7:4], ID2 [3:0]

start:  set   TX
        oen   TX
        ldi   r5, 0
        pop   r6
        pop   r7
        swap  r7
        pop   r2
        or    r7, r2
        call  newadr
        bra   idle                  ; the timer does not run yet: no pause

; ---- cut short: the pause is over already
short:  shl   r6
        shr   r6
        bra   idle

; ---- not a right request: forget the synchronisation, wait for a pause
bad:    shl   r6
        shr   r6                    ; bit 15 = 0
        bra   pause

; ---- a right request that is not answered here: step over another's answer
quiet:  setd  16
        call  pulse
        bcs   idle
pause:  call  pulse3                ; 9 us without a pulse
        bcc   pause

; ---- wait for a start bit; the stopped timer never reaches the deadline
idle:   ldi   r3, 0
        sett  r3
        call  pulse3
        cmpi  r3, PPER
        beq   bad                   ; the first pulse must be N
        mov   r4, r3
        mov   r0, r2
        ldw   r2, 2 * T3 - EARLY
        add   r0, r2
        ldi   r1, 8                 ; start bit 0; the 1 falls out after 13 bits

; ---- one pulse: at the next bit's middle, or at the boundary before it
next:   call  pulse3
        bcs   short
        cmp   r4, r3
        beq   bad                   ; the same polarity twice
        mov   r4, r3
        sub   r2, r0
        cmpi  r2, WIN
        bcs   mid
        ldi   r3, T3
        add   r2, r3
        cmpi  r2, WIN
        bcs   next                  ; a boundary pulse
        bra   bad                   ; mistimed, or a middle without its pulse
mid:    ldw   r3, 2 * T3
        add   r0, r3
        mov   r3, r4
        shr   r3                    ; P is a 1, N a 0
        rcl   r1
        bcc   next

; ---- 14 bits: 0 CB A4..A0 I4..I0 PB 1. End bit, parity, length
        setd  3
        mov   r2, r6
        shl   r2
        bcs   synced
        setd  7
synced: call  pulse
        bcc   bad                   ; too long
        cmpi  r4, PPER
        bne   bad                   ; end bit 0
        call  parity
        bcc   bad                   ; ones with the end bit must be odd
        shl   r6
        setc
        rcr   r6                    ; synchronised

; ---- whose, and which call
        shl   r1                    ; 00 CB A4..A0  I4..I0 PB 1 0
        ldw   r3, 0x3FAE            ; 0 1 11111 10101 1 1
        cmp   r1, r3
        beq   bcast
        mov   r2, r1
        swap  r2
        xor   r2, r6
        shr   r1
        shr   r1
        shr   r1
        andi  r1, 0x1F              ; I4..I0
        mov   r3, r6
        andi  r3, 0x1F              ; own address
        andi  r2, 0x3F              ; CB and the address, the latter 0 if own
        beq   cb0
        cmpi  r2, 0x20
        bne   quiet                 ; another slave's

        cmpi  r1, 16                ; CB = 1
        bcc   cb1hi
        cmpi  r3, 0
        beq   wrid1
        cmpi  r1, 0
        bne   quiet
        swap  r6                    ; Delete_Address, answer 0000 (r1 = 0)
        andi  r6, 0x1F
        ori   r6, SYNCH
        swap  r6
        ori   r6, S0
        ldi   r4, 0x40
        bra   send

wrid1:  mov   r4, r1                ; Write_ID_Code_1
        ori   r4, 0x60
        shl   r1
        shl   r1
        shl   r1
        shl   r1
        xor   r1, r7
        andi  r1, 0xF0
        xor   r7, r1
        ldi   r1, 0
        bra   send

cb1hi:  cmpi  r1, 20
        bcs   rdcode
        cmpi  r1, 30
        beq   status
        cmpi  r1, 28
        bne   quiet
        call  reset                 ; Reset_Slave
send6:  ldi   r1, 6
        bra   send

bcast:  call  reset
        bra   report

rdcode: mov   r2, r7                ; nibble I1..I0 of r7, from the top
        shl   r1
        shl   r1
        addi  r1, 5 - 64            ; rotations by 17 bits: 5, 9, 13, 17
rdc1:   rcl   r2
        djnz  r1, rdc1              ; bound 17
        mov   r1, r2
        bra   send

status: ldi   r1, 0
        mov   r2, r6
        andi  r2, S0
        beq   send
        ldi   r1, 1
        bra   send

cb0:    cmpi  r3, 0
        beq   assign
        mov   r4, r1                ; the host byte is I4..I0 as it came
        cmpi  r1, 16
        bcc   wrpar
        mov   r2, r6                ; Data_Exchange
        andi  r2, EN
        beq   quiet
        popnb r5                    ; r5 stays when the inbox is empty
        mov   r1, r5
        bra   send
wrpar:  ori   r6, EN                ; Write_Parameter
        bra   send

assign: mov   r4, r1                ; Address_Assignment
        ori   r4, 0x20
        mov   r6, r1
        call  newadr
        bra   send6

; ---- answer r1[3:0]: 0 I3..I0 PB 1, middle of the start bit = first fall
send:   andi  r1, 15
        call  parity
        rcl   r1                    ; PB
        setc
        rcl   r1                    ; end bit
        rev8  r1
        shr   r1                    ; start bit in bit 0, end bit the last 1
        ldi   r2, T3
        sett  r2
        waitd 1
sbit:   not   r1
        waitd 1
        outr  TX, r1                ; first half: the bit inverted
        not   r1
        waitd 1
        outr  TX, r1                ; second half: the bit
        shr   r1
        bne   sbit                  ; bound 7
report: cmpi  r4, 128
        bcc   repdn
        push  r4
repdn:  jmp   pause

; ---- working address = stored address, data disabled, S0 = 0
reset:  ldi   r4, 0x50
        swap  r6
        andi  r6, 0x1F
newadr: mov   r2, r6                ; r6 = the address
        ori   r2, SYNCH
        swap  r2
        or    r6, r2
        ret

; ---- C = 1 if r1 has an odd number of ones; r2, r3 lost
parity: mov   r2, r1
        mov   r3, r1
par1:   shr   r2
        xor   r3, r2
        tst   r2, r2
        bne   par1                  ; bound 16
        shr   r3
        ret

; ---- the next pulse: C = 0, r2 = its start, r3 = PPER or NPER, the timer
; restarted about 0.75 us after the start; C = 1 at the deadline (pulse3: 3 ticks)
pulse3: setd  3
pulse:  wt0   P                     ; the end of the last one
        wt0   N
look:   bp1   P, gotp
        bp1   N, gotn
        bdr   none
        bra   look
gotp:   rdcyc r2
        ldi   r3, WIDTH
gotp1:  bp0   P, look               ; a spike
        djnz  r3, gotp1
        ldi   r3, PPER
        bra   got
gotn:   rdcyc r2
        ldi   r3, WIDTH
gotn1:  bp0   N, look
        djnz  r3, gotn1
        ldi   r3, NPER
got:    sett  r3
        clc
        ret
none:   setc
        ret
