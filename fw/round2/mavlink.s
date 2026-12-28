; mavlink.s: one MAVLink component (a camera) on a full-duplex 57,600 baud UART.
;
; What it does
;   Thread 1 receives MAVLink 2 (FD) and MAVLink 1 (FE) packets on RX, checks
;   id and checksum, reports each to the host, and hands the reply to every
;   COMMAND_LONG meant for this component to thread 0. Thread 0 is the only
;   sender: it sends host messages (MAVLink 2) and COMMAND_ACKs (in the
;   version of the command) whole and in turn, with one seq count. A waiting
;   COMMAND_ACK goes before the next host message.
;
; Pins
;   ui3 (11) RX, uo5 (21) TX, both idle high.
;   Scratch between the threads, leave unconnected: uio0-7 (a byte, thread 1
;   to thread 0), uo2 STB (byte valid: thread 1 sets it, thread 0 clears it),
;   uo3 V2 (packet being received is MAVLink 2), uo4 REPORT (rx pushes what
;   it receives), uo6 ACKM (thread 0 takes its request from thread 1).
;
; Host interface (load at 0, start thread 0 only; it starts thread 1)
;   inbox 0:  requests, one after another: len id0 id1 id2 crc_extra payload[len]
;   outbox 1: reports: magic len seq sysid compid id0 id1 id2 payload[len] status
;             status 0 = known id and good checksum, 1 = anything else.
;             MAVLink 2 with incompat not 0: no report.
;   Outbox 0 and inbox 1 are not used.
;
; Limits
;   CLK_HZ 10 MHz to 60 MHz and up to the assert below. The host must empty
;   outbox 1 at the line rate. Once a request has begun its bytes must keep
;   coming (thread 0 waits for them inside the packet). One COMMAND_ACK is
;   outstanding at a time: thread 1 does not receive from 1.5 bits after such
;   a command until thread 0 has taken the reply, which is a few characters
;   before the end of the COMMAND_ACK (TASK.md 6: the other side is silent).
;
; TASK.md facts relied on: KR4.1 KR4.2 KR4.5 (packets), KR4.7 KR4.9 KR4.10
;   KR4.13 (checksum), KR4.3 KR4.4 KR4.8 (flags), KR4.6 KR4.11 KR4.15
;   (COMMAND_LONG, truncation), KR4.12 KR4.28 (status), KR4.14 (seq),
;   KR4.16 KR4.17 KR4.18 KR4.19 KR4.26 KR4.27 KR4.29 (COMMAND_ACK),
;   KR4.24 KR4.25 (line).

.equ CLK_HZ, 60000000
.equ SYSID, 1               ; own system id, 1..255
.equ COMPID, 100            ; own component id, 1..255
.equ CMD_OK, 2500           ; the one supported command

.equ BAUD, 57600
.equ BIT,  (CLK_HZ + BAUD/2) / BAUD         ; cycles per bit (send)
.equ HALF, (CLK_HZ + BAUD) / (2*BAUD)       ; cycles per half bit (receive)
.equ POLY, 0x8408                           ; CRC-16/MCRF4XX, reflected
.assert CLK_HZ >= 10000000, "mavlink.s needs CLK_HZ of at least 10 MHz"
.assert BIT < 65536, "CLK_HZ too high for the 16-bit timer"

.equ RX,     ui3
.equ TX,     uo5
.equ STB,    uo2
.equ V2,     uo3
.equ REPORT, uo4
.equ ACKM,   uo6

.org 0
        set   TX                ; both threads start here
        rds   r0
        andi  r0, 0x40          ; thread id
        bne   t1

; ---------------------------------------------------------------- thread 0: send
; r0 byte, r1 crc, r2 bits left, r3 payload bytes left, r4 magic, r5 CRC_EXTRA,
; r6 POLY, r7 seq
        ldi   r0, 0xFF
        outoe r0                ; uio0-7 driven: the byte between the threads
        start
        ldw   r2, BIT
        sett  r2
        waitd 12                ; idle before the first start bit

idle:   clr   ACKM
        ldi   r4, 0xFD
idle1:  bp1   STB, ack          ; a COMMAND_ACK goes first
        bfe   idle1
        bra   send
ack:    set   ACKM
        bp1   V2, send
        ldi   r4, 0xFE

send:   call  getb              ; len
        mov   r3, r0
        mov   r0, r4
        call  tx                ; magic, before the checksum starts
        ldw   r1, 0xFFFF
        mov   r0, r3
        call  tx
        cmpi  r4, 0xFE
        beq   send1
        ldi   r0, 0
        call  tx                ; incompat (tx leaves r0 = 0)
        call  tx                ; compat
send1:  mov   r0, r7
        inc   r7
        call  tx                ; seq
        ldi   r0, SYSID
        call  tx
        ldi   r0, COMPID
        call  tx
        call  getb
        call  tx                ; id0
        cmpi  r4, 0xFE
        beq   send2
        call  getb
        call  tx                ; id1
        call  getb
        call  tx                ; id2
send2:  call  getb
        mov   r5, r0            ; CRC_EXTRA
        inc   r3
        bra   send4
send3:  call  getb              ; payload
        call  tx
send4:  djnz  r3, send3
        xor   r1, r5            ; checksum over CRC_EXTRA, not sent
        ldi   r2, 8
send5:  shr   r1
        bcc   send6
        xor   r1, r6
send6:  djnz  r2, send5
        mov   r0, r1
        call  tx                ; ck0; this leaves r1 = ck1
        mov   r0, r1
        call  tx                ; ck1
        bra   idle

; next byte of the request, from the host or from thread 1
getb:   bp1   ACKM, getb1
        pop   r0
        ret
getb1:  wt1   STB
        inb   r0
        clr   STB
        ret

; send r0[7:0] and take it into the checksum; returns after the whole stop bit
tx:     andi  r0, 0xFF
        xor   r1, r0
        ldw   r6, POLY
        ldw   r2, BIT
        sett  r2
        ldi   r2, 8
        clr   TX                ; start bit
tx1:    shr   r1
        bcc   tx2
        xor   r1, r6
tx2:    shr   r0
        waitd 1
        wrc   TX
        djnz  r2, tx1
        waitd 1
        set   TX                ; stop bit
        waitd 1
        ret

; ---------------------------------------------------------------- thread 1: receive
; r0 byte, r1 crc, r2 bytes received but not yet in the crc, r3 magic, then
; {compid, sysid} of the sender, r4 payload bytes left, r5 incompat, id, then
; command, r6 count, then target_system, then 0 if meant for this component,
; r7 {CRC_EXTRA, status}: status 1 if the id is unknown or the checksum wrong
t1:
hunt:   clr   REPORT
        call  rx
        outr  V2, r0            ; FD: 1, FE: 0
        mov   r3, r0
        cmpi  r0, 0xFD
        beq   head
        cmpi  r0, 0xFE
        bne   hunt
head:   call  rx                ; len
        mov   r4, r0
        ldw   r1, 0xFFFF        ; the checksum starts with len, still in r2
        bp0   V2, head1
        call  rx                ; incompat
        mov   r5, r0
        call  rx                ; compat
        cmpi  r5, 0
        bne   hunt              ; signed or unknown flag: drop
head1:  push  r3
        push  r4
        set   REPORT
        call  rx                ; seq
        call  rx                ; sysid
        mov   r3, r0
        call  rx                ; compid
        swap  r0
        or    r3, r0
        call  rx                ; id0
        mov   r5, r0
        bp0   V2, head2
        call  rx                ; id1
        swap  r0
        or    r5, r0
        call  rx                ; id2
        bra   head3
head2:  ldi   r0, 0
        push  r0
        push  r0
head3:  ldi   r7, 1             ; unknown until found
        cmpi  r0, 0
        bne   pay
        ldih  r7, 50            ; HEARTBEAT
        cmpi  r5, 0
        beq   known
        ldih  r7, 152           ; COMMAND_LONG
        cmpi  r5, 76
        beq   known
        ldih  r7, 223           ; ENCAPSULATED_DATA
        cmpi  r5, 131
        beq   known
        ldih  r7, 147           ; TUNNEL
        ldw   r6, 385
        cmp   r5, r6
        bne   pay
known:  dec   r7                ; low byte 0

; payload, read as a COMMAND_LONG whatever it is; bytes past len count as 0
pay:    ldi   r6, 28
pay1:   call  getp              ; params
        bcs   pay2
        djnz  r6, pay1
pay2:   call  getp              ; command
        mov   r5, r0
        call  getp
        swap  r0
        or    r5, r0
        call  getp              ; target_system
        mov   r6, r0
        call  getp              ; target_component
        cmpi  r6, SYSID         ; make r6 = 0 if it is meant for this component
        bne   pay3              ; system 0: yes; another system: no
        mov   r6, r0
        beq   pay3              ; component 0: yes
        cmpi  r0, COMPID
        bne   pay3              ; another component: no
        ldi   r6, 0
pay3:   call  getp              ; the rest
        bcc   pay3

        clr   REPORT
        or    r2, r7            ; last byte and CRC_EXTRA go into the crc together
        call  rx                ; ck0
        call  rx                ; ck1: r1 = crc after ck0, equal to ck1 if all is right
        xor   r1, r0
        beq   stat
        ldi   r7, 1             ; bad checksum: as an unknown id
stat:   push  r7                ; low byte: the status
        swap  r7
        cmpi  r7, 152           ; only for a good COMMAND_LONG
        bne   hunt
        cmpi  r6, 0
        bne   hunt

; the COMMAND_ACK, as a request to thread 0: len id0 [id1 id2] crc_extra payload
        waitd 6                 ; timing: the report pushes; from the middle of the last data bit to 1.5 bits after the stop bit
        ldi   r0, 10
        bp1   V2, mine1
        ldi   r0, 3
mine1:  call  put
        ldi   r0, 77
        call  put
        bp0   V2, mine2
        ldi   r0, 0
        call  put
        call  put
mine2:  ldi   r0, 143
        call  put
        mov   r0, r5            ; command
        call  put
        swap  r0
        call  put
        ldw   r1, CMD_OK
        ldi   r0, 0             ; result: accepted
        cmp   r5, r1
        beq   mine3
        ldi   r0, 3             ; unsupported
mine3:  call  put
        bp0   V2, mine5         ; MAVLink 1: that was all
        ldi   r0, 0             ; progress, result_param2
        ldi   r1, 5
mine4:  call  put
        djnz  r1, mine4
        mov   r0, r3            ; the sender: sysid, compid
        call  put
        swap  r0
        call  put
mine5:  jmp   hunt

; one byte to thread 0, returns when it has been taken; keeps r0
put:    outb  r0
        set   STB
        wt0   STB
        ret

; next payload byte: C = 0; or r0 = 0 and C = 1 when there is none left
getp:   ldi   r0, 0
        cmpi  r4, 1
        bcs   rx5
        dec   r4
; receive one character into r0 (and r2), push it if REPORT; C = 0 on return.
; The crc is one character behind: r2 goes into r1 during the start bit, where
; there is time for the 16 steps of the last payload byte with CRC_EXTRA.
; Returns 1.5 bits before the next start bit can come.
rx:     wt1   RX                ; stop bit
        wt0   RX                ; start bit
        ldw   r0, HALF
        sett  r0
        waitd 1
        xor   r1, r2
        swap  r2
        andi  r2, 0xFF          ; Z: one byte
        ldi   r2, 8
        beq   rx1
        ldi   r2, 16
rx1:    ldw   r0, POLY
rx2:    shr   r1
        bcc   rx3
        xor   r1, r0
rx3:    djnz  r2, rx2
        ldi   r2, 8
rx4:    waitd 2
        rdc   RX
        rcr   r0                ; the last bit shifted out is POLY bit 7: C = 0
        djnz  r2, rx4
        swap  r0
        andi  r0, 0xFF
        mov   r2, r0
        bp0   REPORT, rx5
        push  r0
rx5:    ret
