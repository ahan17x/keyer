; onewire_link.s: Keyer as a 1-Wire device (slave), standard speed.
;
; What it does. For each message in the inbox: pops the length L and the L
; data bytes, waits for a bus reset (a low of at least RST_US = 250 us; any
; shorter low, such as a stray slot meant for another device, is ignored),
; answers with a presence pulse (PDH = 30 us after the reset's rising edge,
; PDL = 120 us low), receives 8 write slots (each sampled 30 us after its
; falling edge, LSB first) and pushes that command byte to the outbox, then
; answers 8 x L read slots with the data bytes, LSB first: for a 0 it pulls
; the line low within a few cycles of the master's falling edge (well inside
; the master's 6 us low) and releases it 30 us after that edge; for a 1 it
; leaves the line alone. Then it starts over with the next message.
;
; Pins. uio4 = the 1-Wire line, open drain (OD 4): the core only pulls it low
; or releases it, never drives it high. Pull-up and master are external.
;
; Host interface (thread 0 only; thread 1 is not used).
;   Inbox, per transaction: L (1 to 8), then L data bytes.
;   Outbox, per transaction: the command byte the master wrote.
;
; Limits. Standard speed only (no overdrive; commands 0x3C and 0x69 are not
; treated specially). L must be 1 to 8; the master must read exactly 8 x L
; bits. All L data bytes are popped before the reset is awaited, so the host
; must have delivered them by then. Delays come from a 1 us timer tick,
; US = CLK_HZ / 1 MHz cycles (CLK_HZ a multiple of 1 MHz gives exact times;
; checked for 10, 50 and 60 MHz). The reset is recognised 250 us into its low.
;
; TASK.md facts relied on: K7.1 (open drain), K7.2 (LSB first), K7.3 and K7.9
; (reset low >= 480 us, slot low <= 120 us: threshold 250 us), K7.4 and
; K7.12 (presence 15 to < 60 us after the rising edge, 60 to 240 us long),
; K7.5 and K7.6 (write slot sampled 15 to 60 us after its falling edge),
; K7.7 and K7.8 (read-0 held low past 15 us, released by 60 us), K7.10
; (master timing: low A = 6 us in read slots).

        .equ CLK_HZ, 60000000
        .equ US, (CLK_HZ + 500000) / 1000000   ; timer period: 1 us in cycles
        .equ RST_US, 250        ; low longer than this is a reset (120 < 250 < 480)
        .equ PDH_US, 30         ; reset rising edge to presence
        .equ PDL_US, 120        ; presence low time
        .equ SAMPLE_US, 30      ; write slot sample point after the falling edge
        .equ HOLD_US, 30        ; read-0 release point after the falling edge
        .equ DQ, 4              ; uio4

        .assert US >= 2, "CLK_HZ too low for a 1 us timer tick"
        .assert US < 65536, "CLK_HZ too high for a 16-bit timer period"

start:  od      DQ                      ; open drain, released

; ---- 1. pop L and the data bytes ---------------------------------------
; The data words end up in r4..r7: r4 = byte1:byte0, r5 = byte3:byte2, ...
txn:    pop     r1                      ; r1 = L
        mov     r2, r1                  ; r2 = bytes still to pop
        ldi     r3, 4                   ; four words
pack:   mov     r4, r5                  ; shift the word queue down
        mov     r5, r6
        mov     r6, r7
        ldi     r7, 0
        cmpi    r2, 0
        beq     packnx
        pop     r7                      ; low byte of this word
        dec     r2
        beq     packnx
        pop     r0                      ; high byte of this word
        swap    r0
        or      r7, r0
        dec     r2
packnx: djnz    r3, pack

        ldw     r0, US                  ; r0 = timer period of 1 us, kept from here on

; ---- wait for a reset ----------------------------------------------------
        wt1     DQ                      ; line high (also skips our own last release)
rstlo:  wt0     DQ                      ; a low begins
        sett    r0                      ; time it in 1 us ticks
        setd    RST_US
        wt1t    DQ                      ; high again before RST_US: a slot, ignore it
        bcc     rstlo
        wt1     DQ                      ; reset: wait for its rising edge

; ---- presence ------------------------------------------------------------
        sett    r0                      ; t = 0 at the rising edge
        waitd   PDH_US
        clr     DQ                      ; pull low
        waitd   PDL_US
        set     DQ                      ; release

; ---- 2. receive the command byte (8 write slots, LSB first) ---------------
        ldi     r3, 8
wbit:   wtf     DQ                      ; master's falling edge
        sett    r0
        waitd   SAMPLE_US
        rdc     DQ                      ; C = line level
        rcr     r2                      ; into bit 15; after 8 bits the byte is r2[15:8]
        djnz    r3, wbit
        swap    r2
        push    r2

; ---- 3. answer 8 x L read slots ------------------------------------------
        shl     r1
        shl     r1
        shl     r1                      ; r1 = 8 x L bits
        ldi     r2, 16                  ; bits left in r4
rbit:   shr     r4                      ; C = next bit (LSB first)
        wtf     DQ                      ; master's falling edge
        wrc     DQ                      ; 0: pull low before the master releases; 1: leave alone
        sett    r0
        waitd   HOLD_US
        set     DQ                      ; release
        dec     r2
        bne     rnext
        mov     r4, r5                  ; next word
        mov     r5, r6
        mov     r6, r7
        ldi     r2, 16
rnext:  djnz    r1, rbit

        jmp     txn
