; sle44xx_reader.s: Keyer plays the card reader (the interface device) of an
; SLE 4432/4442 memory card, for fw/sle44xx.s on another tile of the same
; chip (F-013 3 in docs/FACTORY_LOG.md). Not a catalogue entry: it is the
; stimulus that lets the sle44xx card run on the bench with nothing wired
; outside (docs/BENCH.md 8.6 item 3, tools/bench_cases/sle44xx_loop.py).
;
; What it does. Thread 0 only (thread 1 is not started). It pops one
; outgoing-data command from the host, then plays this script once, the
; script of the sle44xx judge's rtl_case() with its RTL_TIMING (fixed half
; periods of 10 us, CLK at 50 kHz; tools/judges/test_judge_sle44xx.py,
; tools/protomodels_sle44xx.py Reader), and halts:
;   - 100 us with RST and CLK low and I/O released;
;   - reset: RST high, 5.5 us, one 10 us CLK pulse, 5.5 us, RST low; then
;     32 pulses (10 us low, 10 us high), I/O sampled just before each rise:
;     the ATR, LSB first; 10 us after the last fall I/O must be released;
;   - 20 us gap, then the command: I/O released for 12 us, CLK rises, I/O
;     falls 4.5 us later (START), CLK falls 6.5 us after that; 24 bits
;     (control, address, data, each LSB first) and one more 0, each put on
;     I/O 5 us into a 10 us low time and clocked by a 10 us high pulse; 10
;     us low, CLK rises, I/O is released 4.5 us later (STOP; this is pulse
;     0 of the outgoing data), CLK falls 6.5 us after that;
;   - 8 N pulses reading the N outgoing bytes as the ATR (sampled before
;     each rise, LSB first); 10 us after the last fall I/O must be
;     released; then 20 us and 50 us more, and the results go out.
;
; Pins. RST = uo6 (pin 22), CLK = uo7 (pin 23): outputs. The host loops
; them back with crossbar v2 (SEMANTICS 18.3) so that every tile reads
; them as ui3 and ui4, the card's RST and CLK: LOOP byte 0 = 0x86 (ui3 <-
; uo6), byte 1 = 0x87 (ui4 <- uo7). I/O = uio4 (pin 4), open drain: this
; tile and the card's tile both own uio4 (OWN byte 4 = both bits), so the
; pad is the wired-AND of the two drives (16.3) with the pull-up as the
; high level, as on a real card. This tile only pulls I/O low or lets it
; go. No other pin is touched.
;
; Host interface (thread 0).
;   Inbox: control, address, data, N (the bytes the card sends back: 256 -
;   address for 30h, 4 for 31h and 34h). Popped before the script starts.
;   Outbox, pushed as they are read: the 4 ATR bytes after the 32nd ATR
;   pulse, each outgoing byte after its 8th pulse, then one status byte at
;   the end: bit 0 I/O was low 10 us after the 32nd ATR pulse, bit 1 I/O
;   was low before the START, bit 2 I/O was low 10 us after the last
;   outgoing pulse (the rule breaks the judge's Reader logs as errors). 0
;   on a good run. Then the thread halts.
;
; Timing. Timer tick = 0.5 us (TICK = CLK_HZ / 2000000 cycles: 25 at 50
; MHz, 30 at 60 MHz); every edge is the slot after a WAITD, so the half
; periods are exact to the tick and the edges sit one or two slots after
; their tick. RST and CLK reach the card's tile through LOOP in the same
; cycle (18.3) and its synchroniser 2 cycles later (5.2); the card answers
; within 2.5 us of a CLK fall (fw/sle44xx.s), long before the 10 us
; sample. I/O rises through the pull-up alone (neither tile drives a
; shared pin high, 16.3): on the bench that is the FPGA's weak pull-up.
;
; Limits. Outgoing-data commands only (30h, 31h, 34h): a processing
; command (33h, 38h, 39h, 3Ch) or a break is not played. N must be 1 to
; 11 (the outbox holds the 4 ATR bytes, N bytes and the status, 16 in
; all; the pushes do not wait, so a byte that finds the outbox full is
; lost). N = 0 is read as 65536. The script runs once per start; restart
; the thread (PC 0) for another. CLK_HZ must be a multiple of 2 MHz for
; exact half periods (else each tick rounds down by under one cycle) and
; at least 8 MHz (see the .assert).

        .equ CLK_HZ, 60000000
        .equ RST, uo6
        .equ CLK, uo7
        .equ IO, uio4

        .equ TICK, CLK_HZ / 2000000     ; cycles per 0.5 us tick
        .assert TICK >= 4, "sle44xx_reader.s: CLK_HZ below 8 MHz"
        .equ T_LEAD, 200                ; 100 us before the reset
        .equ T_RST, 11                  ; 5.5 us: RST to CLK, CLK to RST (t10, t11 >= 4 us)
        .equ T_HALF, 20                 ; 10 us: CLK high and CLK low
        .equ T_SETUP, 10                ; 5 us into a low time: the reader's data change
        .equ T_I1, 24                   ; 12 us: I/O high before START (t1 >= 10 us)
        .equ T_SS, 9                    ; 4.5 us: CLK rise to START/STOP (t2, t6 >= 4 us)
        .equ T_SS2, 13                  ; 6.5 us: START/STOP to CLK fall (t3 >= 4 us)
        .equ T_GAP, 40                  ; 20 us between operations
        .equ T_END, 100                 ; 50 us at the end

; ---------------------------------------------------------------- start
        od   IO                 ; I/O open drain, released
        clr  RST
        clr  CLK
        pop  r0                 ; control
        pop  r1                 ; address
        swap r1
        or   r0, r1             ; r0 = address:control, sent LSB first
        pop  r1                 ; data
        pop  r2                 ; N
        ldi  r7, 0              ; status
        ldw  r3, TICK
        sett r3
        waitd T_LEAD            ; 100 us idle

; ---------------------------------------------------------------- reset and ATR
        set  RST
        waitd T_RST
        set  CLK                ; the pulse under RST
        waitd T_HALF
        clr  CLK
        waitd T_RST
        clr  RST                ; the card puts ATR bit 0 on I/O
        ldi  r3, 16
a1:     call rdbit
        rcr  r4                 ; ATR bits 0 to 15
        djnz r3, a1
        ldi  r3, 16
a2:     call rdbit
        rcr  r5                 ; ATR bits 16 to 31
        djnz r3, a2
        waitd T_HALF            ; 10 us after the 32nd fall
        bp1  IO, a3
        ori  r7, 1              ; I/O not released after the ATR
a3:     pushnb r4               ; ATR byte 0
        swap r4
        pushnb r4               ; byte 1
        pushnb r5               ; byte 2
        swap r5
        pushnb r5               ; byte 3
        waitd T_GAP

; ---------------------------------------------------------------- command
        bp1  IO, c0
        ori  r7, 2              ; I/O low before the START
c0:     waitd T_I1              ; I/O high, CLK low
        set  CLK
        waitd T_SS
        clr  IO                 ; START: I/O falls while CLK is high
        waitd T_SS2
        clr  CLK
        ldi  r3, 16
c1:     shr  r0                 ; control, then address, LSB first
        call wrbit
        djnz r3, c1
        ldi  r3, 8
c2:     shr  r1                 ; data, LSB first
        call wrbit
        djnz r3, c2
        clc
        call wrbit              ; one more pulse with I/O low
        waitd T_HALF
        set  CLK                ; pulse 0 of the outgoing data
        waitd T_SS
        set  IO                 ; STOP: I/O released while CLK is high
        waitd T_SS2
        clr  CLK                ; the card puts bit 0 of byte 0 on I/O

; ---------------------------------------------------------------- outgoing data
ob:     ldi  r3, 8
ob1:    call rdbit
        rcr  r6                 ; bits enter at bit 15: the byte ends in r6[15:8]
        djnz r3, ob1
        swap r6
        pushnb r6
        dec  r2
        bne  ob                 ; bound 11
        waitd T_HALF            ; 10 us after the last fall
        bp1  IO, e1
        ori  r7, 4              ; I/O not released after the last byte
e1:     waitd T_GAP
        waitd T_END
        pushnb r7               ; status
        halt

; ---------------------------------------------------------------- one pulse
; CLK has been low since the last fall (or the RST fall). rdbit: after a
; full low time, C = I/O (the card's bit), then a high pulse. wrbit: C is
; the bit to send; it goes on I/O T_SETUP into the low time (open drain: 0
; pulls, 1 releases), then the rest of the low time and a high pulse.
rdbit:  waitd T_HALF
        rdc  IO
        set  CLK
        waitd T_HALF
        clr  CLK
        ret

wrbit:  waitd T_SETUP
        wrc  IO
        waitd T_HALF - T_SETUP
        set  CLK
        waitd T_HALF
        clr  CLK
        ret
