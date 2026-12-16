; cjtag.s -- compact JTAG (IEEE 1149.7) probe (DTS) in OScan1 on two pins.
;
; What it does. At start it brings the target online: TMSC driven low, a
; reset escape (8 TMSC toggles while TCKC is high), three TCKC clocks with
; TMSC low, a selection escape (6 toggles), the 12 OAC/EC/CP bits
; 0,0,1,1,0,0,0,1,0,0,0,0, then one OScan1 packet with TMS = 0
; (Test-Logic-Reset to Run-Test/Idle). After that, for each host message it
; runs one DR scan from Run-Test/Idle: packets TMS 1,0,0, then 8n data
; packets (TDI = message bits, byte 0 first, LSB first, TMS 1 on the last),
; then TMS 1 and TMS 0 back to Run-Test/Idle. The TDO bits of the data
; packets are the reply.
;
; Pins. TCKC = uo5 (pin 21), push-pull output, idle low.
;       TMSC = uio4 (pin 4), push-pull: OEN drives, OEF releases (the target
;       has a keeper, K23.9). Driven at every nTDI and TMS bit, released in
;       the high phase of the TMS bit, driven again after the falling edge
;       that ends the TDO bit (K23.8, K23.9). Between messages TCKC is low
;       and TMSC is driven.
;
; Timing. Timer tick P = CLK_HZ/400000 cycles = T/4 (T = 10 us, TCKC
; 100 kHz, K23.16 unverified). Every bit is four ticks: TCKC falls at tick
; 0, TMSC changes at tick 1 (2.5 us after the fall, K23.14), TCKC rises at
; tick 2; tick 3 releases TMSC (TMS bit) or reads TDO (TDO bit, T/4 after
; its rising edge, before its falling edge). Escapes: TCKC rises with TMSC
; low (K23.7), a toggle every T/2, TCKC falls T/2 after the last toggle
; (high for 4.5 T with 8 toggles, 3.5 T with 6).
;
; Host interface. Thread 0 inbox: per message a length n (1..8), then n
; bytes. All n bytes are popped before the scan starts, so the clock never
; pauses inside a scan. Outbox: the n reply bytes (TDO of data packet 8k+i
; is bit i of reply byte k), pushed after the scan.
;
; Limits. n must be 1..8 (not checked). No IR scans. Runs from thread 0
; only. TDO is the TMSC level at tick 3 of the TDO bit. Needs a timer tick
; of at least 24 cycles (CLK_HZ >= 9.6 MHz): the longest path between two
; WAITDs is 12 slots. CLK_HZ should be a multiple of 400 kHz (else T is
; rounded to 4 ticks).
;
; Facts relied on (TASK.md): K23.1 (packet nTDI, TMS, TDO), K23.2 (nTDI),
; K23.3 (reset escape >= 8 edges, 8 sent), K23.4 (selection escape, 6
; edges), K23.5 (OAC 1100, EC 1000, CP 0000, bit 0 first), K23.6 (three
; clocks between escapes), K23.7, K23.8, K23.9, K23.10 (TAP), K23.12 (LSB
; first), K23.13 (TAP in Test-Logic-Reset after the 12 bits), K23.14,
; K23.16 (100 kHz, unverified).

        .equ CLK_HZ, 60000000
        .equ P, CLK_HZ / 400000          ; T/4 in cycles: 150 at 60 MHz, 125 at 50 MHz
        .assert P >= 24, "tick too short for the slot budget (CLK_HZ >= 9.6 MHz)"
        .assert P <= 65535, "tick too long for the timer"
        .equ TCKC, uo5
        .equ TMSC, uio4
        .equ OAC, 0x8C                    ; 12 bits, bit 0 first: 0,0,1,1, 0,0,0,1, 0,0,0,0

; register use: r0 TMS of a packet / scratch, r1..r4 the 64-bit scan chain
; (r1 low, r4 high), r5 n, r6 inner counter, r7 outer counter

start:  pp   TMSC
        clr  TMSC
        oen  TMSC                         ; first write: TMSC low (TCKC is low)
        clr  TCKC
        ldw  r0, P
        sett r0
        waitd 2                           ; TMSC low >= T/2 before the first rise

; reset escape: 8 toggles
        clc
        call obit                         ; TCKC rises with TMSC low
        ldi  r7, 4
esc1:   waitd 1
        set  TMSC
        waitd 2
        clr  TMSC
        waitd 1
        djnz r7, esc1                     ; bound 4

; three clocks with TMSC low (the first fall ends the escape)
        ldi  r7, 3
clk3:   clc
        call obit
        djnz r7, clk3                     ; bound 3

; selection escape: 6 toggles
        clc
        call obit
        ldi  r7, 3
esc2:   waitd 1
        set  TMSC
        waitd 2
        clr  TMSC
        waitd 1
        djnz r7, esc2                     ; bound 3

; OAC, EC, CP: 12 bits, bit 0 first (the first fall ends the escape)
        ldi  r1, OAC
        ldi  r7, 12
oacl:   shr  r1
        call obit
        djnz r7, oacl                     ; bound 12

; first OScan1 packet: TMS 0, Test-Logic-Reset to Run-Test/Idle
        ldi  r0, 0
        call pkt
        call tail

; ---------------------------------------------------------------- one message
main:   pop  r5                           ; n
        ldi  r7, 8                        ; load: byte i goes to chain byte i, inverted (nTDI)
ldl:    call sh8
        mov  r0, r5
        add  r0, r7
        cmpi r0, 9                        ; i = 8 - r7 < n  <=>  n + r7 >= 9
        bcs  ldn
        pop  r0
        xori r0, 0xFF
        swap r0
        or   r4, r0
ldn:    djnz r7, ldl                      ; bound 8
        mov  r6, r5
        shl  r6
        shl  r6
        shl  r6                           ; 8n data packets
        ldw  r0, P
        sett r0
        ldi  r0, 1
        call pkt                          ; Run-Test/Idle -> Select-DR
        ldi  r0, 0
        call pkt                          ; -> Capture-DR
        call pkt                          ; -> Shift-DR (C = its TDO, a don't-care)
dl:     rcr  r4                           ; TDO in at the top, next nTDI out to C
        rcr  r3
        rcr  r2
        rcr  r1
        ldi  r0, 0
        djnz r6, dnot
        ldi  r0, 1                        ; last data packet: Shift-DR -> Exit1-DR
        call pkt
        bra  dend
dnot:   call pkt
        bra  dl                           ; bound 64
dend:   rcr  r4                           ; the last TDO in: reply = chain bytes 8-n..7
        rcr  r3
        rcr  r2
        rcr  r1
        ldi  r0, 1
        call pkt                          ; Exit1-DR -> Update-DR
        ldi  r0, 0
        call pkt                          ; -> Run-Test/Idle
        call tail
        ldi  r7, 8                        ; unload: push chain bytes 8-n..7
ul:     cmp  r5, r7                       ; i = 8 - r7 >= 8 - n  <=>  r7 <= n
        bcs  uln
        push r1
uln:    call sh8
        djnz r7, ul                       ; bound 8
        jmp  main

; tail: after the last packet, TCKC falls and TMSC is driven again 2.5 us later
tail:   waitd 1
        clr  TCKC
        waitd 1
        oen  TMSC
        ret

; ---------------------------------------------------------------- routines
; obit: one TCKC clock, TMSC = C. Entry one tick before the bit starts;
; returns at tick 3 of the bit.
obit:   waitd 1                           ; tick 0
        clr  TCKC
        waitd 1                           ; tick 1
        wrc  TMSC
        waitd 1                           ; tick 2
        set  TCKC
        waitd 1                           ; tick 3
        ret

; pkt: one OScan1 packet, nTDI = C, TMS = r0[0]. Entry one tick before the
; packet starts; returns at tick 3 of the TDO bit with C = TDO.
pkt:    waitd 1                           ; nTDI bit, tick 0
        clr  TCKC
        waitd 1                           ; tick 1
        wrc  TMSC
        oen  TMSC                         ; drive again (after the TDO bit's falling edge)
        waitd 1                           ; tick 2
        set  TCKC
        waitd 2                           ; TMS bit, tick 0
        clr  TCKC
        waitd 1                           ; tick 1
        outr TMSC, r0
        waitd 1                           ; tick 2
        set  TCKC
        waitd 1                           ; tick 3: release in the TMS bit's high phase
        oef  TMSC
        waitd 1                           ; TDO bit, tick 0: the target drives TDO
        clr  TCKC
        waitd 2                           ; tick 2
        set  TCKC
        waitd 1                           ; tick 3
        rdc  TMSC                         ; C = TDO
        ret

; sh8: chain >>= 8, a zero byte in at the top
sh8:    ldi  r6, 8
s8l:    shr  r4
        rcr  r3
        rcr  r2
        rcr  r1
        djnz r6, s8l                      ; bound 8
        ret
