; eeprom93xx.s: Keyer as a 93C66 Microwire EEPROM, x16 organisation,
; 8-bit address (task T2-58). Thread 0 only; thread 1 is not used.
;
; What it does. Keyer is the slave. The master selects it with CS, clocks
; a READ in on SI (start bit 1, opcode 10, A7..A0, all taken on SK rising
; edges) and Keyer answers on SO: a dummy 0 under the SK clock that takes
; A0, then D15..D0 of a word, MSB first, one bit after each SK rise, and
; further words with no dummy 0 between them for as long as CS stays high
; (sequential read). The memory's content is a stream from the host: each
; word clocked out is the next word of thread 0's inbox, whatever the
; address. SO is released from reset, and after each CS fall, until the SK
; rise that takes A0; it is driven push-pull from that rise until CS falls.
; An instruction that is not READ (opcode other than 10) is ignored: SO
; stays released until CS falls.
;
; Pins. CS = ui3 (pin 11), SK = ui4 (pin 12), SI = ui5 (pin 13): inputs.
; SO = uio4 (pin 4): push-pull while it carries read data, output enable
; off (released; the external pull-up gives 1) at all other times.
;
; Host interface (thread 0).
;   Inbox: the memory stream, two bytes per word, high byte first. The
;     next word is fetched into registers as soon as the previous one has
;     been clocked out (or before the first READ), so it is ready for D15.
;     A fetched word the master does not clock out (CS falls first) is
;     kept and is the first word of the next READ: no word is lost.
;   Outbox: one byte per READ, its address A7..A0, pushed at the SK rise
;     that takes A0 (non-blocking; 16 READs fit before the host must read).
;   The host starts thread 0 at address 0.
;
; Timing. Every wait is a two-instruction loop that checks CS and SK (or
; CS and the inbox), so an SK rise or a CS fall reaches the pad at most
; RESP_CYC = 8 core cycles later (2-cycle synchroniser, a 4-cycle loop,
; one instruction): within TPD (KT58.9, 250 ns) and TCZ (KT58.10, 200 ns)
; for CLK_HZ >= 40 MHz; the .assert lines below check it from CLK_HZ.
; No timer is used, so nothing depends on CLK_HZ except those checks.
; Size: 80 words at 60 MHz and at 50 MHz.
;
; Limits. SK at most 1 MHz with high and low times of at least 500 ns
; (the TASK's rate; the word boundary needs about 36 cycles between two
; SK rises, checked below). KT58.11's 2 MHz is not supported. CS must
; fall with SK low (KT58.14) and must not fall while SK is high. Only READ
; is served; ERASE, WRITE, EWEN and the other instructions are ignored. If
; the inbox runs dry in the middle of a READ the word is not ready and SO
; carries stale bits (the judge queues every word that is read).
;
; Facts relied on (TASK.md): KT58.1 (CS low deselects and resets),
; KT58.2 (instruction starts with a CS rise, SK low), KT58.3 (start bit =
; first 1 on SI at an SK rise), KT58.4 (x16 READ: 1, 10, A7..A0, D15..D0),
; KT58.5/KT58.13 (SI taken on SK rise), KT58.6 (dummy 0, MSB first, SO
; changes after the SK rise), KT58.7 (dummy 0 under A0's clock), KT58.8
; (sequential read, no dummy between words), KT58.9 (TPD 250 ns), KT58.10
; (TCZ 200 ns), KT58.11 (master's limits), KT58.12 (SO high-Z except
; while carrying read data), KT58.14 (CS falls with SK low).

        .equ  CLK_HZ, 60000000

        .equ  CS, ui3                   ; pin 11
        .equ  SK, ui4                   ; pin 12
        .equ  SI, ui5                   ; pin 13
        .equ  SO, uio4                  ; pin 4

; Timing budget, all in core cycles at CLK_HZ.
        .equ  TPD_CYC, CLK_HZ / 4000000         ; 250 ns, KT58.9 (15 at 60 MHz, 12 at 50)
        .equ  TCZ_CYC, CLK_HZ / 5000000         ; 200 ns, KT58.10 (12 at 60 MHz, 10 at 50)
        .equ  RESP_CYC, 8                       ; edge on the pad to SO on the pad, worst case
        .equ  SKP_CYC, CLK_HZ / 1000000         ; shortest SK period served (1 MHz)
        .equ  SKH_CYC, CLK_HZ / 2000000         ; shortest SK high or low time (500 ns)
; Word boundary: from an SK rise, 5 cycles to see it, then 15 slots
; (WRC .. the second BP0 of the next wait loop) before the next rise must
; be looked for.
        .equ  WORD_CYC, 5 + 2 * 15
        .assert RESP_CYC <= TPD_CYC, "SO after an SK rise would miss TPD (CLK_HZ too low)"
        .assert RESP_CYC <= TCZ_CYC, "SO release after CS fall would miss TCZ (CLK_HZ too low)"
        .assert WORD_CYC < SKP_CYC, "word boundary too slow for a 1 MHz SK (CLK_HZ too low)"
        .assert 8 < SKH_CYC, "SK high or low time too short to be seen (CLK_HZ too low)"

; Registers: r1 byte from the inbox, r2 bit counter, r3 opcode / address,
; r5 word being shifted out, r6 bytes of the next word held in r7 (0..2),
; r7 next word (right-aligned while incomplete; kept until clocked out).

start:  pp    SO
        clr   SO                        ; uio_out[4] = 0: the dummy 0 is ready
        oef   SO                        ; released (KT58.12)
        ldi   r6, 0
        ldi   r7, 0

; CS low: deselect (KT58.1). Release SO within TCZ.
desel:  oef   SO
        clr   SO

; Idle: fetch the next word if it is not held yet, until CS rises.
idle:   cmpi  r6, 2
        beq   idlew
il:     bp1   CS, sel
        bfe   il
        pop   r1
        swap  r7
        or    r7, r1
        inc   r6
        bra   idle
idlew:  wt1   CS

; Selected (KT58.2). Wait for the start bit (KT58.3): the first SK rise
; with SI = 1.
sel:
sb:     wt0   SK
sbl:    bp0   CS, desel
        bp0   SK, sbl
        bp0   SI, sb

; Opcode, two bits (KT58.4, KT58.5).
        ldi   r3, 0
        ldi   r2, 2
op:     wt0   SK
opl:    bp0   CS, desel
        bp0   SK, opl
        rdc   SI
        rcl   r3
        djnz  r2, op
        cmpi  r3, 2
        bne   other

; Address A7..A1.
        ldi   r3, 0
        ldi   r2, 7
ad:     wt0   SK
adl:    bp0   CS, desel
        bp0   SK, adl
        rdc   SI
        rcl   r3
        djnz  r2, ad

; A0: drive the dummy 0 under its clock (KT58.6, KT58.7).
        wt0   SK
a0l:    bp0   CS, deselb
        bp0   SK, a0l
        oen   SO                        ; dummy 0, push-pull
        rdc   SI
        rcl   r3                        ; r3 = A7..A0
        pushnb r3                       ; outbox: the address

; Make sure the next word is held, then shift it out.
fill:   cmpi  r6, 2
        beq   word
fw:     bp0   CS, deselb
        bfe   fw
        pop   r1
        swap  r7
        or    r7, r1
        inc   r6
        bra   fill

; A copy of desel within BP0 reach of the data-phase loops.
deselb: oef   SO
        clr   SO
        bra   idle

word:   mov   r5, r7
        ldi   r2, 16
dbit:   shl   r5                        ; C = next bit, MSB first
        wt0   SK
dl:     bp0   CS, deselb
        bp0   SK, dl
        wrc   SO                        ; within TPD of the SK rise (KT58.9)
        djnz  r2, dbit

; D0 is out: the word is used. Fetch the next (KT58.8) while SK is high.
        popnb r7
        bcc   none
        popnb r1
        bcc   one
        swap  r7
        or    r7, r1
        bra   word                      ; r6 stays 2
none:   ldi   r6, 0
        ldi   r7, 0
        bra   fill
one:    ldi   r6, 1
        bra   fill

; Not a READ: stay released until CS falls.
other:  wt0   CS
        bra   desel
