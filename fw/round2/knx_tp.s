; knx_tp.s: a KNX TP1 link-layer device (9600 bit/s), task R2-39. One thread, any tile (250 words).
;
; What it does: receives every telegram on the bus, checks it, acknowledges those addressed to it (ACK, NACK or BUSY),
; and sends the host's telegrams after the idle time, bit by bit against the bus: when a pulse shows in a bit where it
; sends none it has lost, stops at once and receives the rest. Then it reads the answer.
;
; Pins:  uo5 TX  out  1 = active pulse (pulls the bus down); 0 at reset
;        ui3 RX  in   1 = a pulse on the bus, our own included
;
; Host interface (thread 0; thread 1 is not used):
;   inbox   own address high, low, mode (bit 0: busy), once. Then requests: n (7 to 22) and n octets, control octet
;           first, no check octet; n = 7 + L, control octet 10R1PP00. The next one after the end byte of the last.
;   outbox  per telegram: 00, octet for every octet heard, then the end byte: 80 + 40 sent whole + 20 frame error +
;           10 lost, this came instead + the answer 0 none, 1 ACK, 2 NACK, 3 BUSY. The end byte of a received telegram
;           is pushed 18 T after its last start edge, before the acknowledgement goes out.
;
; Timing: one timer tick P is T/6 = 17.35 us (T = 104.10 us at 60 MHz, 104.04 at 50, 104.00 at 3). A bit is: pulse
;   on at tick 0, sample at tick 1, pulse off at tick 2. NOW restarts at every start edge received. A telegram ends
;   18 T after its last start edge, an answer is awaited until 30 T, and after 35 T of silence a new telegram may
;   begin; characters before that (acknowledgements of others, the rest of a refused telegram) are ignored. Our start
;   is 2 to 4 ticks after 50, 53 or 150 T of idle; the last look at RX is 3 slots before the pulse.
;
; Limits: CLK_HZ from 3 MHz. PUSH and POP block: the host must empty the outbox (2000 cycles a byte is enough) and
;   deliver a request without long gaps. A telegram lost to a refused one (extended) leaves no record.
;
; Facts relied on (TASK.md): KR39.1 to KR39.10, KR39.12 to KR39.20, KR39.22 to KR39.25; KR39.11 (examples) in tests.
;
; Registers: r0 pulses to send, bit 0 first (0 when receiving), else scratch   r1 samples / octet   r2 scratch
;   r3 own address   r4 end byte so far, 40 = sending; bit 0 busy mode, bit 1 addressed to us
;   r5 XOR of the octets << 8 | their number (+ 40h - L once L is known: a good telegram ends as FF48)
;   r6 request: 0 none, {1, n} first byte here, {control + 1, n} waiting; while and after sending: characters left
;   r7 last two octets; when idle the wait: W50 or W150

.equ CLK_HZ, 60000000
.equ TX, uo5
.equ RX, ui3
; cycles per tick, T/6
.equ P, (CLK_HZ / 1000 * 10408 + 300000) / 600000
.assert P * 6 * 1000 >= 104 * (CLK_HZ / 1000), "bit time below 104 us"
.assert P * 6 * 9600 <= CLK_HZ, "bit time above 1/9600 s"
.assert P >= 52, "too few slots per tick: CLK_HZ must be 3 MHz or more"

.equ QUIET, 142                 ; idle ticks after which the bus is silent: 35 T after a start edge
.equ W50, 40                    ; (302 - QUIET) / 4: start 50 T + 2 ticks after the last stop bit
.equ W150, 190                  ; (902 - QUIET) / 4
.equ PACK,  0x267               ; pulses of CC, start bit first: start, ~data, parity 0
.equ PNACK, 0x3E7               ; 0C
.equ PBUSY, 0x27F               ; C0

start:  clr   TX
        ldw   r2, P
        sett  r2                ; idle time counts from here
        setd  QUIET
        ldi   r5, 0
        ldi   r6, 0
        ldi   r7, W50
        pop   r3
        swap  r3
        pop   r2
        or    r3, r2
        pop   r4
        ori   r4, 0x80
        wt1t  RX
        bcc   tele

; ---- the bus has been silent for QUIET ticks
quiet:  mov   r2, r6
        swap  r2
        andi  r2, 0xFF
        bne   q2                ; a request not yet begun stays
q1:     cmpi  r6, 2
        bcs   q3
        pop   r2                ; the rest of a lost one
        dec   r6
        bra   q1
q3:     ldi   r6, 0
q2:     andi  r4, 1
        ori   r4, 0x80
        ldi   r5, 0

idle:   bp1   RX, it
        bdr   i1
        setd  255
i1:     mov   r1, r6
        shl   r1
        bcs   have              ; the control octet is here (its bit 7 is 1)
        bfe   idle
        pop   r2                ; never waits: not empty
        cmpi  r6, 0
        beq   i2
        swap  r2                ; second byte: control octet, r6 = {ctrl + 1, n}
        or    r6, r2
        bra   idle
i2:     mov   r6, r2            ; first byte: n, r6 = {1, n}
        ldih  r6, 1
        bra   idle
it:     bra   tele

have:   mov   r1, r6
        swap  r1
        andi  r1, 0xFF          ; ctrl + 1
        bp1   RX, it
        mov   r0, r7
        mov   r2, r1
        andi  r2, 0x24
        xori  r2, 0x24
        bne   h0
        ori   r0, 4             ; 53 T for 50 T; 150 T stays
h0:     xori  r1, 0xFE          ; ~ctrl
        ori   r4, 0x40
h1:     bp1   RX, it
        rdt   r2
        shr   r2
        shr   r2
        cmp   r2, r0
        bcs   h1
        call  pat
        ldw   r2, P
        sett  r2
        bp1   RX, it            ; the last look, 3 slots before the pulse
        call  char
        andi  r6, 0xFF
        bra   oct

; ---- wait for silence; every character in between is ignored
gap:    setd  QUIET
gw:     ldi   r7, W50
gx:     wt1t  RX
        bcs   quiet
        call  edge
        bra   gap

rxn:    waitd 6                 ; timing: PUSH, POP never wait here
        setd  36
        wt1t  RX
        bcs   endrx
tele:   andi  r4, 0xBF
        call  edge
oct:    call  dec
        cmpi  r5, 0
        bne   o1
        mov   r0, r1
        andi  r0, 0xD3
        cmpi  r0, 0x90
        bne   gap
o1:     push  r2
        push  r1
        inc   r5
        mov   r2, r1
        swap  r2
        xor   r5, r2
        mov   r2, r5
        andi  r2, 0xFF
        cmpi  r2, 6
        bne   o2
        mov   r2, r1
        andi  r2, 0x0F
        sub   r5, r2
        addi  r5, 0x40
        mov   r2, r1
        andi  r2, 0x80
        bne   o3
        cmp   r7, r3
        bne   o2
o3:     ori   r4, 2
o2:     andi  r7, 0xFF
        swap  r7
        or    r7, r1
        mov   r2, r4
        andi  r2, 0x40
        beq   rxn
        cmpi  r6, 0
        beq   sent
        dec   r6
        beq   chk
        pop   r1
        xori  r1, 0xFF
        bra   t1
chk:    mov   r1, r5
        swap  r1
        andi  r1, 0xFF
t1:     call  pat
        waitd 12                ; timing: PUSH, POP never wait here
        call  char
        bra   oct

; ---- a telegram that was not ours has ended: 18 T after its last start edge
endrx:  ldw   r2, 0xFF48
        cmp   r5, r2
        beq   e1
        ori   r4, 0x20
e1:     mov   r2, r4
        andi  r2, 0xF0
        ldw   r0, PACK
        mov   r1, r4
        andi  r1, 2
        beq   noack
        mov   r1, r4
        andi  r1, 0x20
        bne   nack
        mov   r1, r4
        andi  r1, 1
        beq   ack
        xori  r0, PACK ^ PBUSY
        inc   r2
        inc   r2
        bra   ack
nack:   ldw   r0, PNACK
        inc   r2
ack:    inc   r2
        push  r2
        ldi   r1, 0
        ldih  r1, 4
        waitd 48                ; timing: PUSH never waits here
        call  char
        bra   gap
noack:  push  r2
        setd  QUIET - 42
        bra   gw

; ---- ours went out whole: read the answer
sent:   waitd 6                 ; timing: PUSH never waits here
        setd  108
        ldi   r7, W50
        wt1t  RX
        bcs   none
        call  edge
        setd  QUIET
        call  dec
        ldi   r2, 0xC0
        mov   r0, r4
        andi  r0, 0x20
        bne   a0
        cmpi  r1, 0xCC
        beq   a1
        cmpi  r1, 0x0C
        beq   a2
        cmpi  r1, 0xC0
        beq   a3
        cmpi  r1, 0
        bne   a0
a3:     ldi   r7, W150
        inc   r2
a2:     inc   r2
a1:     inc   r2
a0:     push  r2
        bra   gx
none:   ldi   r2, 0xC0
        push  r2
        setd  QUIET - 114
        bra   gx

; ---- one character. edge: the start edge was just seen. char: start now, r0 = pulses (bit 0 first)
edge:   ldw   r2, P
        sett  r2
        ldi   r0, 0
        ldi   r1, 0
        ldih  r1, 4             ; a 1 that falls out after 11 bits
char:
cl:     shr   r0
        wrc   TX
        waitd 1
        rdc   RX
        rcr   r1
        bp1   TX, ck
        bp0   RX, ck
        mov   r2, r4            ; a pulse that is not ours
        andi  r2, 0x40
        beq   ck
        ldi   r0, 0             ; lost: no more pulses
        xori  r4, 0x50
ck:     waitd 1
        delay 2
        clr   TX
        waitd 4
        bcc   cl
        ret

; ---- r1 = the 11 samples: r1 = octet, r2 = 0, frame error in r4
dec:    mov   r2, r1
d1:     xor   r0, r2            ; r0 was 0
        shr   r2
        bne   d1                ; bound 15
        shl   r1
        bcs   d2                ; stop bit 0
        shr   r0
        bcc   d3
d2:     ori   r4, 0x20
d3:     shl   r1
        not   r1
        swap  r1
        andi  r1, 0xFF
        ret

; ---- r1 = ~octet: r0 = pulses, r1 ready for char
pat:    mov   r2, r1
        ldi   r0, 1
p1:     bp1   RX, pt
        xor   r0, r2
        shr   r2
        bne   p1                ; bound 7
        shr   r0
        bcc   p2
        ldih  r1, 1
p2:     setc
        rcl   r1
        mov   r0, r1
        ldi   r1, 0
        ldih  r1, 4
        ret
pt:     jmp   tele
