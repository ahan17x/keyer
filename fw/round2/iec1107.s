; iec1107.s: an electricity meter's IEC 62056-21 (IEC 61107) port, mode C,
; tariff device side: sign-on, identification, option select, data readout
; with repeats, programming mode with BCC and parity checks.
;
; Pins    uio4 (4)  TX, meter to reading head (HHU), push-pull, idle high
;         ui3  (11) RX, HHU to meter, idle high
; Thread  0 only, started by the host at address 0. Fits any tile.
;
; Inbox   3 bytes once: initial rate code, offered rate code (0 = 300 Bd ...
;         6 = 19200 Bd), reaction time n in 10 ms. Then texts ended by 80h, in
;         the order they are needed: identification, readout or operand,
;         replies. 80h alone as a reply = ACK, 81h alone = break.
; Outbox  C0h + code: readout at that rate; D0h + code: programming mode;
;         82h: NAK after a readout; each command SOH ... ETX, then 80h good
;         or 81h damaged. A character with a parity error shows as '?'.
;
; Line    1 start, 7 data LSB first, even parity, 1 stop (KR25.2, 3, 27), half
;         duplex (KR25.1). The timer runs at 4 ticks a unit, CLK_HZ / 1200
;         halved once per rate step (KR25.7, 8; error 0.03 % at 60 MHz, limit
;         KR25.4), and restarts at every start edge, sent or received. Bits
;         are sampled in mid-bit (KR25.5); a character is over for the receiver
;         at the middle of its parity bit, 1.5 units before the next can start.
; Waits   in 1 ms ticks: reaction n x 10 + 2 ms (KR25.18); no option message or
;         no NAK 1694 ms (KR25.17, 19); a BCC that does not come 1452 ms (a
;         pause is at most 1400 ms, a repeated command comes after 1500 ms).
; Rules   request and address KR25.12, 25; option table KR25.13 to 15; BCC
;         KR25.9, 10; break KR25.16; NAK KR25.24, 25; operand message KR25.28;
;         examples KR25.26.
; Limits  the address is fixed (10203). CLK_HZ 1.5 to 65 MHz. The stop bit is
;         not checked. No partial blocks (EOT), no inactivity timeout.
;
; Registers  r0 scratch, r1 character, r2 timer period (a quarter unit), r3 BCC
;            (>= 100h: a parity error), r4 n << 8 | initial code, r5 offered
;            code, r6 saved LR or command hash, r7 next byte or count

.equ CLK_HZ, 60000000
.equ TX, 4
.equ RX, 11
.equ Q300, (CLK_HZ + 600) / 1200        ; a quarter unit at 300 Bd
.equ MS, (CLK_HZ + 500) / 1000          ; 1 ms
.equ SOH, 0x01
.equ STX, 0x02
.equ ETX, 0x03
.equ ACK, 0x06
.equ LF, 0x0A
.equ CR, 0x0D
.equ NAK, 0x15
.equ TICKS, 242                         ; ms in one round of rxt
.assert Q300 < 65536, "CLK_HZ above 78 MHz: a quarter unit does not fit"
.assert MS < 65536, "CLK_HZ above 65.5 MHz: 1 ms does not fit"
.assert CLK_HZ >= 1500000, "CLK_HZ below 1.5 MHz: too few slots a bit"

        set   TX                ; the level before the driver
        oen   TX
        pop   r4                ; initial rate code
        pop   r5                ; offered rate code
        pop   r0                ; n
        swap  r0
        or    r4, r0

; ---- sign-on, at the initial rate
idle:   mov   r0, r4
        andi  r0, 7
        call  srate
hunt:   call  rx
hunt2:  cmpi  r1, '/'
        bne   hunt
req:    ldi   r7, '?'
        call  expect
        call  rx
        cmpi  r1, '!'
        beq   bang              ; no address
zeros:  cmpi  r1, '0'           ; leading zeros do not count
        bne   digit
        call  rx
        bra   zeros
digit:  cmpi  r1, '1'
        bne   hunt2
        ldi   r7, '0'
        call  expect
        ldi   r7, '2'
        call  expect
        ldi   r7, '0'
        call  expect
        ldi   r7, '3'
        call  expect
        ldi   r7, '!'
        call  expect
bang:   ldi   r7, CR
        call  expect
        ldi   r7, LF
        call  expect

; ---- identification
        call  react
        pop   r7
        ldi   r1, '/'
        call  body
        ldi   r1, CR
        call  tx
        ldi   r1, LF
        call  tx

; ---- option select message: ACK V Z Y CR LF, or none
        ldi   r3, 9             ; Y = 9 if none comes: readout, initial rate
        ldi   r0, 7
        call  rxt
        bcc   settle
        cmpi  r1, '/'
        beq   req               ; the HHU signs on again
        call  rx                ; V
        call  rx                ; Z
        mov   r7, r1
        addi  r7, -48
        call  rx                ; Y
        mov   r3, r1
        addi  r3, -48
        call  rx                ; CR
        call  rx                ; LF
        call  react
settle: mov   r0, r4            ; r0 = rate code, r1 = what goes to the host
        andi  r0, 7
        ldi   r1, 0xC0
        cmpi  r3, 2
        bcc   setl              ; Y not 0 or 1
        cmp   r7, r5
        beq   offer
        cmpi  r7, 0
        bne   setl              ; Z neither offered nor 0
        bra   mode
offer:  mov   r0, r5
mode:   cmpi  r3, 1
        bne   setl
        ldi   r1, 0xD0
setl:   or    r1, r0
        push  r1
        call  srate
        cmpi  r1, 0xD0
        bcc   oper

; ---- data readout, again after each NAK
rdout:  pop   r7
        ldi   r1, STX
        mov   r3, r1            ; so that the BCC starts after the STX
        call  body
        call  tail
        ldi   r0, 7
        call  rxt
        bcc   idle              ; no NAK: the session is over
        cmpi  r1, NAK
        bne   idle
        ldi   r1, 0x82
        push  r1
        call  react
        bra   rdout

; expect: the next character must be r7, else hunt for a request
expect: rdlr  r6
        call  rx
        cmp   r1, r7
        bne   hunt2
        jmpr  r6

; ---- programming mode: the operand message, then commands
oper:   ldi   r7, 'P'
        call  head
        pop   r7
        ldi   r1, STX
        bra   block

reply:  call  react
        pop   r7
        cmpi  r7, 0x80
        beq   ack
        bcc   brk
        ldi   r1, STX
        mov   r3, r1
block:  call  body
        call  tail

cmd:    call  rx
        cmpi  r1, SOH
        bne   cmd
soh:    push  r1
        ldi   r3, 0
        ldi   r6, 0
        ldi   r7, 0
char:   call  rx
        cmpi  r1, SOH
        beq   soh               ; the last one stopped short
        cmpi  r1, 0x80
        bcs   parok
        ldih  r3, 1             ; no BCC matches from here on
        ldi   r1, '?'           ; whatever it looks like, not SOH or ETX
parok:  push  r1
        xor   r3, r1
        swap  r6
        xor   r6, r1            ; of 3 characters: second << 8 | first ^ third
        inc   r7
        cmpi  r1, ETX
        bne   char
        ldi   r0, 6
        call  rxt               ; the BCC
        bcc   cmd               ; it does not come: stopped short
        cmp   r1, r3
        bne   bad
        ldi   r1, 0x80
        push  r1
        cmpi  r7, 3
        bne   reply
        ldw   r0, 0x3041        ; exactly B 0 ETX: 30h, 42h ^ 03h
        cmp   r6, r0
        bne   reply
        jmp   idle              ; the HHU's break

bad:    ldi   r1, 0x81
        push  r1
        call  react
        ldi   r1, NAK
        bra   one
ack:    ldi   r1, ACK
one:    call  tx
        bra   cmd

brk:    ldi   r7, 'B'           ; the meter's break
        call  head
        call  tail
        jmp   idle

; ---- subroutines
; body: send r1, then the text: r7 is its first byte, the rest from the inbox
body:   rdlr  r6
body1:  call  tx
        mov   r1, r7
        cmpi  r1, 0x80
        bcc   back
        pop   r7
        bra   body1

; head: send SOH, r7, '0'
head:   rdlr  r6
        ldi   r1, SOH
        mov   r3, r1            ; so that the BCC starts after the SOH
        call  tx
        mov   r1, r7
        call  tx
        ldi   r1, '0'
        bra   last

; tail: send ETX and the BCC
tail:   rdlr  r6
        ldi   r1, ETX
        call  tx
        mov   r1, r3
last:   call  tx
back:   jmpr  r6

; tx: send the 7-bit character r1, r3 ^= r1; returns at the end of the stop bit
tx:     xor   r3, r1
        mov   r0, r1
txpar:  shr   r0
        bcc   txeven
        xori  r1, 0x80          ; even parity in bit 7
txeven: cmpi  r0, 0
        bne   txpar
        ldih  r1, 1             ; stop bit
        shl   r1                ; start bit
        sett  r2
txbit:  shr   r1
        wrc   TX
        waitd 4
        bne   txbit
        ret

; rxt: rx, but give up after r0 x 242 ms: C = 0 none came, C = 1 as rx
rxt:    wt1   RX
        ldw   r1, MS
        sett  r1
rxt1:   setd  TICKS
        wt0t  RX
        bcc   start
        djnz  r0, rxt1
        clc
        ret

; rx: receive a character into r1, bit 7 = parity error; returns with C = 1 in
; the middle of the parity bit, 6 ticks before the character ends
rx:     wt1   RX
        wt0   RX
start:  sett  r2
        ldi   r0, 0
        ldi   r1, 0x80          ; marker: out after 8 bits
        waitd 2
rxbit:  waitd 4
        rdc   RX
        bcc   rxzero
        xori  r0, 0x80
rxzero: rcr   r1
        bcc   rxbit
        swap  r1
        andi  r1, 0x7F
        or    r1, r0
        ret

; react: from the last character received, wait to its end and n x 10 + 2 ms
react:  waitd 6                 ; timing: the push before it never blocks, the host empties the outbox at once
        ldw   r0, MS
        sett  r0
        mov   r0, r4
        swap  r0
        andi  r0, 0xFF
react1: waitd 10
        djnz  r0, react1
        waitd 2
        ret

; srate: r2 = a quarter unit at rate code r0 (0 to 6)
srate:  ldw   r2, Q300
        bra   srate2
srate1: shr   r2
srate2: dec   r0
        bcc   srate1
        ret
