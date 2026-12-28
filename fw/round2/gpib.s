; gpib.s: an IEEE 488 (GPIB) talker and listener (device: SH1 AH1 T6 L4 SR1 DC1 DT1)
;
; What it does. Accepts commands (ATN true) and, when addressed to listen, data;
; when addressed to talk sends the host's messages with EOI on the last byte of
; each, or in serial poll mode the status byte, once; raises SRQ; reports device
; clear and trigger.
;
; Pins. uio0..7 DIO1..8 (low = 1, both ways); ui3 ATN, ui4 IFC, ui5 DAV, ui6 NRFD,
; ui7 NDAC (bus levels, 0 = true); uo2 DAV, uo3 NRFD, uo4 NDAC, uo5 EOI, uo6 SRQ
; (1 = true); uo7 TE (1 = DIO, DAV and EOI reach the bus, 0 = NRFD and NDAC do).
;
; Host. Start thread 0 at word 0; it starts thread 1. Thread 0's inbox: the address
; (0..30), then records 0x01 n d1..dn (message, n = 1..255) and 0x02 s (status byte,
; SRQ = its bit 6). Thread 0's outbox, two bytes an event: 0x01 d data heard, 0x02 c
; command 0x04, 0x08 or 0x14, 0x03 s status byte as polled. Records are read only
; with ATN false, not a listener, not in serial poll mode.
;
; How. Thread 1 only answers ATN: TE off, NDAC true, uio released. Thread 0 is one
; loop that never blocks: its handshake state is in its own NRFD and NDAC pins
; (NRFD, NDAC) = (1,1) not ready, (0,1) ready, (1,0) accepted, (0,0) idle. One event
; may wait for outbox space (r5); while it does no further byte is accepted.
; SRQ is dropped in the instruction before the DAV of the poll's status byte, so a
; poll cut short before its DAV leaves SRQ and the status as they were.
;
; Limits. ATN to TE = 0 and NDAC true: at most 8 cycles, so 200 ns needs 40 MHz or
; more. IFC to idle: under 5 us. T1 is 2 us plus a few cycles.
;
; TASK.md facts relied on: KR13.2 to KR13.5 (levels, bit order, TE), KR13.8, KR13.9,
; KR13.19 (handshakes, T1), KR13.10 to KR13.18 (commands, serial poll, SRQ), KR13.20,
; KR13.21, KR13.23 (ATN and IFC limits), KR13.24 to KR13.28 (EOI, status byte, no
; byte lost, hold off), KR13.30 (addresses).

        .equ CLK_HZ, 60000000
        .equ T1_SLOTS, (CLK_HZ + 999999) / 1000000      ; 2 us in slots of 2 cycles
        .assert T1_SLOTS <= 255, "CLK_HZ above 255 MHz: T1 does not fit DELAY"
        .assert CLK_HZ >= 40000000, "CLK_HZ below 40 MHz: ATN is not answered in 200 ns"

        .equ ATN,   11          ; bus levels, 0 = true
        .equ IFC,   12
        .equ DAV,   13
        .equ NRFD,  14
        .equ NDAC,  15
        .equ ODAV,  18          ; outputs, 1 = true
        .equ ONRFD, 19
        .equ ONDAC, 20
        .equ OEOI,  21
        .equ OSRQ,  22
        .equ TE,    23

        .equ LISTEN, 1          ; r1
        .equ TALK,   2
        .equ SPM,    4          ; serial poll mode
        .equ DONE,   8          ; status byte sent since TE went to 1

; Thread 0: r0 0x20 + address; r1 flags; r2 status byte; r3 message bytes left;
; r4 with r3 = 0 the record type read (0 none), else 0x0100 | byte in hand (0 none);
; r5 event waiting for the outbox, {kind, value}, kind 4 = value only, 0 = none;
; r6, r7 scratch.

        rds   r7
        andi  r7, 0x40
        bne   guard
        delay 15                ; the inputs read 0 at first
        start
        ldi   r1, 0
        ldi   r2, 0
        ldi   r3, 0
        ldi   r4, 0
        ldi   r5, 0
        pop   r0
        addi  r0, 0x20
        bra   main

; ---- Thread 1: ATN true, in any state
guard:  ldi   r0, 0
atnw:   wt0   ATN
        clr   TE
        set   ONDAC
        outoe r0
        wt1   ATN
        bra   atnw

; ---- Thread 0: the loop
main:   bp1   IFC, noifc
        andi  r1, ~(LISTEN | TALK | SPM) & 0xFF
noifc:  tst   r5, r5            ; an event waiting?
        beq   role
        mov   r6, r5
        swap  r6
        andi  r6, 0xFF
        cmpi  r6, 4
        beq   evval
        pushnb r6
        bcc   role
        ldih  r5, 4
evval:  pushnb r5
        bcc   role
        ldi   r5, 0

role:   bp0   ATN, acc
        mov   r6, r1
        shr   r6
        bcs   acc               ; listener
        shr   r6
        bcs   talk

; ---- Neither: off the bus. ATN is tested right before the pins are released, so
; that thread 1's NDAC, two slots or more after an ATN edge, comes later and stays.
        bp0   ATN, main
        clr   ONDAC
        clr   ONRFD
        clr   TE
        ldi   r6, 0
        outoe r6
        mov   r6, r1
        andi  r6, SPM
        bne   main
        tst   r3, r3
        bne   main              ; the message waits for its turn to talk
        bra   rec

; ---- Acceptor: commands, or data as a listener
acc:    bp0   DAV, dav
        set   ONDAC
        tst   r5, r5
        bne   main              ; not ready before the last event is out
        clr   ONRFD
        bra   main
dav:    bp0   ONDAC, main2      ; already accepted
        set   ONRFD
        tst   r5, r5
        bne   main
        inb   r7
        xori  r7, 0xFF
        bp0   ATN, cmd
        ldih  r7, 1             ; data byte heard
event:  mov   r5, r7
accept: clr   ONDAC
main2:  bra   main

cmd:    andi  r7, 0x7F
        cmp   r7, r0
        beq   mla
        cmpi  r7, 0x3F
        beq   unl
        mov   r6, r7
        xori  r6, 0x60
        cmp   r6, r0
        beq   mta
        andi  r6, 0x60          ; 0x40..0x5F is now 0x20..0x3F
        cmpi  r6, 0x20
        beq   ota
        cmpi  r7, 0x18
        beq   spe
        cmpi  r7, 0x19
        beq   spd
        cmpi  r7, 0x14
        beq   report
        mov   r6, r1
        andi  r6, LISTEN
        beq   accept
        cmpi  r7, 0x04
        beq   report
        cmpi  r7, 0x08
        bne   accept
report: ldih  r7, 2
        bra   event
mla:    ori   r1, LISTEN
ota:    andi  r1, ~TALK & 0xFF
        bra   accept
mta:    ori   r1, TALK
unl:    andi  r1, ~LISTEN & 0xFF
        bra   accept
spe:    ori   r1, SPM
        bra   accept
spd:    andi  r1, ~SPM & 0xFF
        bra   accept

; ---- One byte of a record
rec:    popnb r7
        bcc   main
        cmpi  r4, 1
        beq   recn
        bcs   rect
        mov   r2, r7            ; status byte
        ldi   r4, 0
        shl   r7
        shl   r7
        swap  r7
        outr  OSRQ, r7
        bra   main
rect:   mov   r4, r7            ; record type
        bra   main
recn:   mov   r3, r7            ; message length
        ldi   r4, 0
main4:  bra   main

; ---- Talker, ATN false
talk:   bp1   TE, talking
        ldi   r6, 0xFF
        bp0   ATN, main4
        outoe r6
        set   TE
        set   ONRFD             ; preset for the next ATN: not ready
        set   ONDAC
        andi  r1, ~DONE & 0xFF
talking:
        mov   r6, r1
        andi  r6, SPM
        beq   data
        tst   r5, r5            ; room for this poll's event first
        bne   main4
        mov   r6, r1
        andi  r6, DONE
        bne   main4
        mov   r7, r2
        clc                     ; EOI false
        bra   put
data:   tst   r3, r3
        beq   rec
        tst   r4, r4
        bne   have
        popnb r4
        bcc   main4
        ldih  r4, 1
have:   mov   r7, r4
        cmpi  r3, 2             ; C = last byte of the message
put:    wrc   OEOI              ; same values on every pass: no change on the bus
        not   r7
        outb  r7
        inr   r7, OSRQ          ; SRQ at DAV: false for a status byte, else as it is
        mov   r6, r1
        andi  r6, SPM
        beq   t1
        ldi   r7, 0
t1:     delay T1_SLOTS
        bp0   TE, main3         ; ATN came and went during the delay
        inw   r6                ; one sample: ATN, IFC, DAV, NRFD false, NDAC true
        swap  r6
        andi  r6, 0xF8
        cmpi  r6, 0x78
        bne   main3
        bp0   NRFD, main3
        outr  OSRQ, r7
        set   ODAV
wacc:   bp1   NDAC, taken
        bp0   ATN, cut          ; no controller does this with DAV true
        bp1   IFC, wacc
cut:    clr   ODAV
main3:  jmp   main
taken:  clr   ODAV
        clr   OEOI
        mov   r6, r1
        andi  r6, SPM
        beq   sent
        mov   r5, r2            ; the event: status byte as sent
        ldih  r5, 3
        ori   r1, DONE
        andi  r2, 0xBF
        jmp   main
sent:   ldi   r4, 0
        dec   r3
        jmp   main
