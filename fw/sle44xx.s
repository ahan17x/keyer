; sle44xx.s: Keyer plays an SLE 4432/4442 memory card (the card side of the
; wire; the reader and the host are outside).
;
; What it does. Thread 0 only (thread 1 is not started). It pops the 4 ATR
; bytes, then follows the reader's edges for ever:
;   - reset (RST rises, a CLK pulse while RST is high, RST falls): the ATR,
;     bit 0 at the RST fall, the next bit after each CLK fall, 32 bits, LSB
;     first, bytes 0 to 3; the CLK fall after the last bit releases I/O.
;   - break (RST rises and falls with no CLK pulse): abort, I/O released,
;     wait for a command. RST rising releases I/O in every state.
;   - command: START (I/O falls while CLK is high), 24 bits on the rising CLK
;     edges (control, address, data, each LSB first), then the STOP (I/O rises
;     while CLK is high). The STOP pulse is pulse 0. The 3 bytes go to the
;     outbox, then by the control byte:
;       30h  outgoing data, 256 - N bytes (N = address)
;       34h, 31h  outgoing data, 4 bytes
;       38h, 3Ch, 39h, 33h  processing: m popped at pulse 0, I/O low from
;            the fall of pulse 0 to the fall of pulse m - 1
;       other  I/O stays released, wait for the next START.
;     Outgoing data: at each CLK fall the next bit (bit 0 of a byte is put
;     out at the fall that ends the previous bit, the first one at the fall
;     of pulse 0); the fall after the last bit releases I/O.
;
; Pins. RST = ui3 (pin 11) and CLK = ui4 (pin 12), inputs. I/O = uio4 (pin 4),
; open drain: the card only pulls it low or releases it (K3.1). No other pin
; is touched.
;
; Host interface (thread 0).
;   Inbox: 4 ATR bytes first (popped at start, kept for every reset), then
;   one byte per outgoing data byte (popped at the CLK fall that puts its
;   bit 0 out) and one byte m (2 to 255) per processing command (popped at
;   the fall of pulse 0). A command broken off keeps what it popped.
;   Outbox: per command (24 bits and the STOP seen), control, address, data.
;   PUSHNB: if the host lets the outbox fill (16 bytes), bytes are dropped
;   rather than stalling the wire.
;
; Limits. No delay and no timeout: every step waits for a reader edge, so the
; firmware runs at any CLK_HZ for which the polling loops answer within
; 2.5 us (K3.8). Worst path from an edge to the change of the card's drive:
; WORST_SLOTS slots (2 core cycles each) plus the 2-cycle synchroniser; the
; .assert below checks it against 2.5 us at CLK_HZ (measured on the
; simulator: at most 18 core cycles, against 150 at 60 MHz and 125 at 50 MHz).
; 115 words. An m below 2 (outside the protocol) leaves I/O released. A POP waits if the host has nothing queued
; (the host keeps bytes queued, so it does not happen in normal use); RST is
; not watched during that wait. The reader's clock count is not checked
; against m. A command with an unknown control byte is still pushed to the
; outbox.
;
; Facts relied on (TASK.md): K3.1 open drain I/O; K3.2 changes only after a
; CLK fall, reader samples at the rise, LSB first; K3.3 reset and ATR; K3.4
; command, START, STOP, STOP pulse = pulse 0; K3.5 outgoing data; K3.6
; processing; K3.7 break; K3.8 2.5 us response; K3.9, K3.10, K3.13 the
; reader's rates and edge spacing (CLK high at least 6 us after START/STOP,
; at least 9.5 us high, 10.5 us low: far longer than any path here); K3.11
; control bytes; K3.12 the ATR comes from the host.

        .equ CLK_HZ, 60000000
        .equ RST, ui3
        .equ CLK, ui4
        .equ IO, uio4

; worst case, in slots, from a reader edge to the card's drive change on
; I/O, counted over the paths below (see the comment at each): the edge is
; seen by the 2-slot polling loop (up to 2 slots after the synchroniser),
; then the instructions up to and including the pin write.
        .equ WORST_SLOTS, 12
        .assert (2 * WORST_SLOTS + 4) * 10000000 <= 25 * CLK_HZ, "the card would answer later than 2.5 us at this CLK_HZ"

; ---------------------------------------------------------------- start
        od   IO                 ; I/O open drain, released
        pop  r4                 ; ATR byte 0
        pop  r1                 ; ATR byte 1
        swap r1
        or   r4, r1             ; r4 = byte1:byte0
        pop  r5                 ; ATR byte 2
        pop  r1                 ; ATR byte 3
        swap r1
        or   r5, r1             ; r5 = byte3:byte2

; ---------------------------------------------------------------- idle: wait for START
; START = I/O falls while CLK is high. I/O low with CLK low is not a START:
; wait for I/O high again first.
idle:   set  IO                 ; release I/O
iA:     bp1  RST, rst_hi
        bp1  IO, iA             ; I/O high: keep looking
        bp0  CLK, iB            ; I/O low with CLK low: not a START
        bra  cmd                ; I/O fell while CLK high: START
iB:     bp1  RST, rst_hi
        bp0  IO, iB             ; wait for I/O high
        bra  iA

; ---------------------------------------------------------------- RST high: reset or break
; Path: RST rise seen by a polling loop, taken BP1 (1), set (1).
rst_hi: set  IO                 ; RST rising releases I/O (K3.7)
rh1:    bp0  RST, idle          ; RST fell with no CLK pulse: break
        bp1  CLK, rh1           ; (CLK high at the RST rise: wait for it to fall)
rh2:    bp0  RST, idle          ; break
        bp0  CLK, rh2           ; CLK rose under RST: this is a reset
rh3:    bp1  RST, rh3           ; wait for the RST fall
; ATR. Path from the RST fall: rh3 loop (1 slot), mov, shr, wrc = 4.
        mov  r1, r4
        shr  r1
        wrc  IO                 ; ATR bit 0 at the RST fall
        ldi  r3, 15
a1:     call wfall
        shr  r1
        wrc  IO                 ; ATR bits 1 to 15
        djnz r3, a1
        mov  r1, r5
        ldi  r3, 16
a2:     call wfall
        shr  r1
        wrc  IO                 ; ATR bits 16 to 31
        djnz r3, a2
        call wfall              ; fall of the 32nd pulse: release
        bra  idle

; ---------------------------------------------------------------- wait for a CLK fall
; wfall: wait for CLK high, then for CLK low. wfl: CLK is known to be high,
; wait for it to go low. Both leave for rst_hi if RST rises. Path from the
; CLK fall: loop (2), ret (1); the caller's write follows.
wfall:  bp1  RST, rst_hi
        bp0  CLK, wfall
wfl:    bp1  RST, rst_hi
        bp1  CLK, wfl
        ret

; wrise: wait for CLK low, then for CLK high (a rising edge).
wrise:  bp1  RST, rst_hi
        bp1  CLK, wrise
wrh:    bp1  RST, rst_hi
        bp0  CLK, wrh
        ret

; ---------------------------------------------------------------- command
; START seen while CLK is high. 24 bits, one per rising CLK edge.
cmd:    ldi  r3, 16
c1:     call wrise
        rdc  IO
        rcr  r0                 ; LSB first: r0 = address:control after 16
        djnz r3, c1
        ldi  r3, 8
c2:     call wrise
        rdc  IO
        rcr  r6                 ; data in r6[15:8]
        djnz r3, c2
        swap r6                 ; data in r6[7:0]
; STOP: I/O rises while CLK is high (after the pulse with I/O low).
s1:     bp1  RST, rst_j
        bp1  IO, s1             ; wait for I/O low
s2:     bp1  RST, rst_j
        bp0  IO, s2             ; wait for I/O high
        bp0  CLK, s1            ; rose with CLK low: not a STOP
        bra  stop
rst_j:  bra  rst_hi             ; (BP range) RST rose while waiting for STOP
; STOP seen; CLK is high: this is pulse 0 (at least 6 us left).
stop:   pushnb r0               ; control
        mov  r1, r0
        swap r1
        pushnb r1               ; address
        pushnb r6               ; data
        andi r0, 0xFF
        ldi  r2, 4
        cmpi r0, 0x34
        beq  rd_out
        cmpi r0, 0x31
        beq  rd_out
        cmpi r0, 0x38
        beq  proc
        cmpi r0, 0x3C
        beq  proc
        cmpi r0, 0x39
        beq  proc
        cmpi r0, 0x33
        beq  proc
        cmpi r0, 0x30
        bne  idle               ; other control byte: wait for the next START
        andi r1, 0xFF           ; N
        ldi  r2, 0
        ldih r2, 1
        sub  r2, r1             ; 256 - N bytes

; ---------------------------------------------------------------- outgoing data
; r2 = bytes. Path from a fall: wfl/wfall loop (2), ret, pop, shr, wrc = 6;
; between bytes: loop (2), ret, dec, bne, pop, shr, wrc = 8; at the end:
; loop (2), ret, dec, bne, bra, set = 7.
rd_out: call wfl                ; fall of pulse 0
ob_byte: pop r1                 ; this byte's bit 0 goes out now
        shr  r1
        wrc  IO
        ldi  r3, 7
ob_bit: call wfall
        shr  r1
        wrc  IO                 ; bits 1 to 7
        djnz r3, ob_bit
        call wfall              ; the fall after bit 7
        dec  r2
        bne  ob_byte
        bra  idle               ; last byte: release

; ---------------------------------------------------------------- processing
; Path from the fall of pulse 0: loop (2), ret, pop, cmpi, bcs, clr = 7.
; Release: loop (2), ret, dec, bne, bra, set = 7.
proc:   call wfl                ; fall of pulse 0
        pop  r2                 ; m
        cmpi r2, 2
        bcs  idle               ; m < 2 (not in the protocol): release
        clr  IO                 ; I/O low from pulse 0
        dec  r2                 ; m - 1 more falls
pl:     call wfall
        dec  r2
        bne  pl
        bra  idle               ; fall of pulse m - 1: release
