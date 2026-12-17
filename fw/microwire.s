; microwire.s: Microwire bus master for a 93LC46A-type serial EEPROM
; (128 x 8 bits, 7 address bits, TASK.md K44.1). Thread 0 only.
;
; What it does. For each host message N, A, D0 .. D(N-1) it sends, each as
; its own CS-high packet: EWEN; for i = 0 .. N-1 a WRITE of Di to A+i,
; each followed by a status check (CS high with no clock until DO is
; high); EWDS; one sequential READ of N bytes from A (10 + 8N clocks). The
; N bytes read go to thread 0's outbox in address order; nothing else does.
;
; Pins. uo5 (pin 21) = CS, uo6 (pin 22) = SK, uo7 (pin 23) = DI (the
; EEPROM's data in), all idle low. uio4 (pin 4) = DO from the EEPROM: read
; only, left in push-pull mode with OE 0 (the reset state); board pull-up.
;
; Host interface. Inbox 0: messages back to back, N (1..8), A (0..128-N),
; then D0 .. D(N-1). Outbox 0: the N bytes read back, per message.
;
; Timing. The thread timer ticks every TICK = CLK_HZ / 1 MHz cycles (1 us),
; set once (SETT) at reset and never restarted. Each message starts with
; SETD 1 after the host wait; every edge after that sits one slot after a
; WAITD on the tick grid. SK is 250 kHz: every high phase and every low
; phase inside a packet is 2 ticks (2 us exactly). DI changes in the slot
; after SK falls (or after CS rises), 2 us before SK rises (K44.14); DO is
; sampled 1 us after SK rises (DO changes 250 ns after the rise, K44.5).
; CS rise to first SK rise: 3 us. Last SK fall to CS fall: 3 us (DI is
; returned to 0 in that span). CS low between packets: 3 us. Status check:
; CS low 3 us after the WRITE, CS high with SK low and no clock, DO first
; read 2 us after CS rose (then polled with WT1), CS falls 3 to 4 us after
; DO goes high (SETD 4 / WAITD 0), then 3 us low before the next packet.
; The first CS rise of a message is 3 to 4 us after SETD 1, so more than
; 3 us after reset and after the previous READ.
;
; Limits. CLK_HZ must be a multiple of 1 MHz and at least 6 MHz
; (--check-timing is clean down to TICK = 6), and TICK must be even below
; 25 MHz (an odd TICK puts a 1-cycle jitter on the edges, too much for
; 2 us +-2 % at low clocks). The next WRITE is prepared while CS is high in
; the status check, before DO is polled: WT1 starts 4.2 us after CS rose at
; 60 MHz, 24 us at 6 MHz. A write cycle that ends before that would see CS
; fall more than 10 us after DO went high; TASK.md's writes take 30 us or
; more from the WRITE's CS fall (K44.9), 27 us or more from this CS rise.
; No timeout on the poll (TASK.md: none required). All message bytes are
; popped before the message's first packet, and the read bytes are pushed
; after the READ packet, so a slow host never stretches a packet. N outside
; 1..8 is not supported (TASK.md excludes it).
;
; TASK.md facts relied on: K44.1 (organisation), K44.3 (instruction bits,
; MSB first, X bits 0), K44.4 (sequential read, dummy 0), K44.5/K44.6
; (TPD, setup/hold, TCSS, TCSL, TCKH, TCKL), K44.7 (TSV), K44.9 (write
; time; poll DO), K44.10 (EWEN before WRITE), K44.11 (status check),
; K44.12/K44.16 (no minimum rate), K44.13 (CS rises with SK low), K44.14
; (shift out on the falling edge), K44.15/K44.18 (start bit on the first
; clock), K44.19 (DI read on SK rise), K44.20/K44.21 (sigrok warnings, last
; bit lost if CS falls with SK), K44.22 (hold).
;
; Registers. r0:r1:r2:r3 = 64-bit byte chain (the message's data bytes,
; D0 first at r0[15:8]; later the read data); r4 = (N << 8) | (A + N),
; r5 = (N << 8) | address of the current WRITE; r6:r7 = the packet's bits,
; left-aligned, MSB first, ended by a 1 sentinel; r5 = 8N for the READ's
; data clocks. EWEN is sent from r4 alone (r4 is set in the first status
; check, the one place r4 = 0).

        .equ CLK_HZ, 60000000
        .equ TICK, CLK_HZ / 1000000         ; timer period: 1 us
        .assert CLK_HZ % 1000000 == 0, "CLK_HZ must be a multiple of 1 MHz"
        .assert TICK >= 6, "CLK_HZ below 6 MHz: too few slots between ticks"
        .assert (TICK % 2 == 0) | (TICK >= 25), "odd TICK below 25: edge jitter"

        .equ CS, uo5
        .equ SK, uo6
        .equ DI, uo7
        .equ DO, uio4

        ; instruction words: bits 15..6 = the 10 bits, bit 5 = sentinel
        .equ W_EWEN, 0x9800 | 0x20          ; 1 00 11 00000
        .equ W_EWDS, 0x8000 | 0x20          ; 1 00 00 00000

start:
        pp      DO                  ; DO: push-pull mode, never driven
        oef     DO
        ldw     r4, TICK
        sett    r4                  ; 1 us ticks, free-running from here on

msg:
        pop     r4                  ; N
        pop     r5                  ; A
        ; D0 .. D(N-1) into the chain, D0 ending at r0[15:8]
        mov     r7, r4
popl:
        call    shift8
        pop     r6
        or      r3, r6
        djnz    r7, popl
        ldi     r7, 8
        sub     r7, r4
        beq     popd
padw:
        call    shift8
        djnz    r7, padw
popd:
        mov     r6, r4
        swap    r6
        or      r5, r6              ; r5 = N << 8 | A
        call    build               ; r6:r7 = WRITE of D0 to A
        call    shift8              ; D1 to the top
        setd    1                   ; back on the tick grid after the host wait
        ldw     r4, W_EWEN
        call    pkt4                ; EWEN; leaves r4 = 0
wloop:
        call    pkt                 ; WRITE
        ; status check: CS low 3 us, then CS high with SK low and no clock
        waitd   3
        set     CS
        waitd   2                   ; DO is read from 2 us after CS rose
        cmpi    r4, 0
        bne     haver4              ; r4 = 0 only after EWEN: set it once
        mov     r4, r5
        swap    r4
        andi    r4, 0xFF
        add     r4, r5              ; r4 = N << 8 | (A + N)
haver4:
        inc     r5
        cmp     r5, r4
        beq     last
        call    build               ; next WRITE (DO is still busy)
        call    shift8
        wt1     DO                  ; busy (DO low) until the write is done
        setd    4
        waitd   0                   ; 3 to 4 us after DO went high
        clr     CS
        bra     wloop               ; next WRITE 3 us later

last:
        ; READ header 1 10 A (sentinel after it) into r0, 8N into r1
        mov     r0, r4
        andi    r0, 0xFF            ; A + N
        mov     r1, r4
        swap    r1
        andi    r1, 0xFF            ; N
        sub     r0, r1              ; A
        swap    r0
        setc
        rcr     r0
        setc
        rcr     r0                  ; 1 1 0 A6..A0 at bits 15..6
        ori     r0, 0x20            ; sentinel
        shl     r1
        shl     r1
        shl     r1                  ; 8N data clocks
        ldw     r6, W_EWDS
        ldi     r7, 0
        wt1     DO                  ; busy (DO low) until the write is done
        setd    4
        waitd   0                   ; 3 to 4 us after DO went high
        clr     CS
        call    pkt                 ; EWDS
        mov     r6, r0
        mov     r5, r1
        call    rpkt                ; READ, data into the chain
        ; data at chain bits 8N-1..0: move byte A to the top, push N bytes
        mov     r7, r4
        swap    r7
        andi    r7, 0xFF            ; N
        mov     r5, r7
        ldi     r6, 8
        sub     r6, r7
        beq     pushs
padr:
        call    shift8
        djnz    r6, padr
pushs:
        mov     r6, r0
        swap    r6
        push    r6                  ; r6[7:0] = chain top byte
        call    shift8
        djnz    r5, pushs
        jmp     msg

; build: r6:r7 = WRITE 1 01 (r5 & 0x7F) (r0[15:8]), left-aligned, sentinel
; after the 18th bit. Leaves the chain alone.
build:
        mov     r7, r0
        swap    r7
        andi    r7, 0xFF
        swap    r7
        ori     r7, 0x80            ; D << 8, sentinel at bit 7
        mov     r6, r5
        andi    r6, 0x7F
        ldih    r6, 0x02
        ori     r6, 0x80            ; 0x280 | A = 1 01 A6..A0
        shl     r7
        rcl     r6
        shl     r7
        rcl     r6
        shl     r7
        rcl     r6
        shl     r7
        rcl     r6
        shl     r7
        rcl     r6
        shl     r7
        rcl     r6                  ; r6 = 1 01 A D7..D2, r7 = D1 D0 1 0..
        ret

; pkt: sends r6:r7 MSB first up to the sentinel, as one packet: CS low
; 3 more ticks, CS high, DI = first bit, first SK rise 3 us after CS rose.
; In the loop the next bit is shifted out while SK is high and written to
; DI in the slot after SK falls (K44.14), 2 us before the next rise.
pkt:
        shl     r7
        rcl     r6                  ; C = first bit (never the sentinel)
        waitd   3
        set     CS
        wrc     DI
        waitd   1
ploop:
        waitd   2
        set     SK
        shl     r7
        rcl     r6                  ; C = next bit; Z: that was the sentinel
        waitd   2
        clr     SK
        beq     pdone
        wrc     DI
        bra     ploop

; pkt4: as pkt, the bits in r4 alone (EWEN).
pkt4:
        shl     r4
        waitd   3
        set     CS
        wrc     DI
        waitd   1
p4loop:
        waitd   2
        set     SK
        shl     r4
        waitd   2
        clr     SK
        beq     pdone
        wrc     DI
        bra     p4loop

; rpkt: READ. As pkt for the 10 header bits in r6 (sentinel after them),
; then r5 more clocks with DI at 0, DO sampled 1 us after each SK rise
; (DO changes 250 ns after it, K44.5) into the chain r0:r1:r2:r3.
rpkt:
        shl     r6
        waitd   3
        set     CS
        wrc     DI
        waitd   1
rhloop:
        waitd   2
        set     SK
        shl     r6
        waitd   2
        clr     SK
        beq     rdata
        wrc     DI
        bra     rhloop
rdata:
        clr     DI                  ; DI held at 0 for the data clocks
rdloop:
        waitd   2
        set     SK
        waitd   1
        rdc     DO                  ; late enough: 750 ns after DO changed
        rcl     r3
        waitd   1
        clr     SK
        rcl     r2
        rcl     r1
        rcl     r0
        djnz    r5, rdloop
; pdone: DI low, CS falls 3 us after the last SK fall.
pdone:
        clr     DI
        waitd   3
        clr     CS
        ret

; shift8: chain r0:r1:r2:r3 <<= 8, zeros in. No registers but the chain.
shift8:
        shl     r3
        rcl     r2
        rcl     r1
        rcl     r0
        shl     r3
        rcl     r2
        rcl     r1
        rcl     r0
        shl     r3
        rcl     r2
        rcl     r1
        rcl     r0
        shl     r3
        rcl     r2
        rcl     r1
        rcl     r0
        shl     r3
        rcl     r2
        rcl     r1
        rcl     r0
        shl     r3
        rcl     r2
        rcl     r1
        rcl     r0
        shl     r3
        rcl     r2
        rcl     r1
        rcl     r0
        shl     r3
        rcl     r2
        rcl     r1
        rcl     r0
        ret
