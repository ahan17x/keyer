; aud.s: SH7058 AUD branch-trace port (TASK 22).
;
; What it does: plays an SH7058 whose AUD is in branch trace mode. The host
; hands thread 0 branch destination addresses (4 bytes each, least
; significant first); each is put on the trace port as the chip does: one
; command nibble 10xx with nAUDSYNC high (K22.7), then nAUDSYNC low for
; exactly 1, 2, 4 or 8 periods, one address nibble each, least significant
; first (K22.8, K22.9); xx and the nibble count come from comparing the
; address with the previous one sent (K22.8, K22.10: starts at 0). Between
; frames nAUDSYNC is high and AUDATA is 0011 (K22.5, K22.6, K22.11: at least
; one idle period after every frame). AUDCK runs all the time (K22.1).
;
; Pins: AUDCK uo5 (21), nAUDSYNC uo6 (22), AUDATA3..0 uio7..uio4 (push-pull,
; driven; AUDATA3 = uio7 = MSB, K22.7). uo7 (23) is a mailbox from thread 0
; to thread 1 (it toggles once per frame; the task leaves uo7 unused).
; uio0..3 stay inputs and are never driven.
;
; Host interface: thread 0's inbox, 4 bytes per address, LSB first. The
; outbox is unused. Start thread 0 at 0; thread 0 starts thread 1 (START),
; and a host that starts both at 0 works too (thread 1 syncs on uo7).
;
; Timing (K22.2, K22.3, K22.4): AUDCK period is AUD_CYC = 5 core cycles,
; high 3, low 2 (60 %). Both threads write AUDCK: thread 0 the rise of
; every other period and the fall of the next, thread 1 the rest, so each
; thread has a fixed 5-slot (10-cycle) schedule:
;   cycle (mod 10)  T0 (even)            T1 (odd)
;   0               SET AUDCK (rise A)
;   1                                    window A: nAUDSYNC
;   2               window A: AUDATA
;   3                                    CLR AUDCK (fall A)
;   4               free (no AUD pin)
;   5                                    SET AUDCK (rise B)
;   6               window B: AUDATA
;   7                                    window B: nAUDSYNC
;   8               CLR AUDCK (fall B)
;   9                                    free (no AUD pin)
; so every AUDATA/nAUDSYNC change is 1 or 2 cycles after the latest rise
; (K22.4). Every code path keeps this schedule: thread 0's code is written
; in 5-instruction rows (q0 SET, q4 CLR), thread 1's likewise (p1 CLR,
; p2 SET); no instruction ever blocks (POP only after BFE saw a byte).
; Thread 0 owns AUDATA, thread 1 owns nAUDSYNC; thread 0 tells thread 1
; about a frame on uo7 one 10-cycle row ahead (uo7 = 1 at T1's p0: frame
; next row; uo7 at p3: 4 or 8 nibbles), and thread 1 reads the size's low
; bit from the command nibble on AUDATA0 (uio4) at p4.
;
; Limits: needs 50 MHz <= CLK_HZ <= 100 MHz (5 cycles = 50..100 ns, and a
; change 2 cycles after a rise is at most 40 ns). At 60 MHz AUDCK is 12 MHz,
; at 50 MHz 10 MHz. The 4 bytes of an address are processed as they come
; (7 rows each); the command nibble is on the pins 154 to 164 cycles after
; the 4th byte enters the inbox (simulated). Bytes that arrive during a
; frame wait in the inbox (16 deep). K22.12 (interrupted frames) is not
; used: every frame is sent complete.
;
; TASK.md facts relied on: K22.1, K22.2, K22.3, K22.4, K22.5, K22.6, K22.7,
; K22.8, K22.9, K22.10, K22.11 (K22.12 not used).

        .equ CLK_HZ, 60000000
        .equ AUD_CYC, 5                     ; AUDCK period in core cycles (fixed by the slot schedule)
        .assert AUD_CYC * 1000000000 / CLK_HZ >= 50, "AUDCK period under 50 ns: CLK_HZ above 100 MHz"
        .assert AUD_CYC * 1000000000 <= 100 * CLK_HZ, "AUDCK period over 100 ns: CLK_HZ below 50 MHz"
        .assert 2 * 1000000000 <= 40 * CLK_HZ, "a change 2 cycles after the rise is over 40 ns: CLK_HZ below 50 MHz"

        .equ AUDCK, uo5
        .equ NSYNC, uo6
        .equ MB, uo7                        ; mailbox thread 0 -> thread 1
        .equ AD0, uio4

; registers, thread 0:
;   r0..r3  address bytes 0..3 as f(b) = (b[7:4] << 12) | (b[3:0] << 4):
;           OUTB gives nibble 2k, SWAP then OUTB gives nibble 2k+1. They
;           hold the previous address (the comparison address) while the
;           next one comes in, and are rotated as each byte arrives.
;   r4      new byte / idle pattern 0x30     r5  temp / command nibble
;   r6      difference bits (RCR, sentinel 8) r7  compare mask
; thread 1: r0 row counter.

; ---------------------------------------------------------------- both threads
        rds   r7
        andi  r7, 0x40
        bne   t1_sync

; ---------------------------------------------------------------- thread 0 start
        ldi   r7, 0x30
        outb  r7                            ; AUDATA = 0011 (released pins read 1111 until OUTOE)
        ldi   r7, 0xF0
        outoe r7                            ; drive uio4..7
        set   NSYNC                         ; nAUDSYNC high before the first rise
        start                               ; thread 1 (no effect if the host started it)
        ldi   r7, 0xFF
        ldih  r7, 0xF0                      ; r7 = 0xF0FF; wait0 turns it into 0xF000
        nop
        nop
        set   MB                            ; q3: thread 1 leaves t1_sync on this
        clr   MB                            ; q4
        set   AUDCK                         ; q0  the first rise
        nop                                 ; q1
        nop                                 ; q2
        bra   wait0                         ; q3

; ---------------------------------------------------------------- thread 1
t1_sync: bp0  MB, t1_sync                   ; leaves at p3
        bra   h                             ; p4
h:      bp1   MB, a1                        ; p0  frame next row?
        clr   AUDCK                         ; p1
        set   AUDCK                         ; p2
        nop                                 ; p3
        bra   h                             ; p4
a1:     clr   AUDCK                         ; p1
        set   AUDCK                         ; p2
        bp1   MB, big                       ; p3  4 or 8 nibbles
        bp1   AD0, t1_n2                    ; p4  command 1001: 2 nibbles
t1_n1:  clr   NSYNC                         ; p0  1 nibble
        clr   AUDCK                         ; p1
        set   AUDCK                         ; p2
        set   NSYNC                         ; p3
        bra   h                             ; p4
t1_n2:  clr   NSYNC                         ; p0
        clr   AUDCK                         ; p1
        set   AUDCK                         ; p2
        nop                                 ; p3
        bra   t1_end                        ; p4
big:    bp1   AD0, t1_n8                    ; p4  command 1011: 8 nibbles
t1_n4:  clr   NSYNC                         ; p0
        clr   AUDCK                         ; p1
        set   AUDCK                         ; p2
        ldi   r0, 1                         ; p3
        bra   t1_low                        ; p4
t1_n8:  clr   NSYNC                         ; p0
        clr   AUDCK                         ; p1
        set   AUDCK                         ; p2
        nop                                 ; p3
        ldi   r0, 3                         ; p4
t1_low: nop                                 ; p0
        clr   AUDCK                         ; p1
        set   AUDCK                         ; p2
        nop                                 ; p3
        djnz  r0, t1_low                    ; p4
t1_end: set   NSYNC                         ; p0
        clr   AUDCK                         ; p1
        set   AUDCK                         ; p2
        nop                                 ; p3
        bra   h                             ; p4

; ---------------------------------------------------------------- thread 0: 8 nibbles
; entered at q4 (from bcc at q3)
n8:     clr   AUDCK                         ; q4
        set   AUDCK                         ; q0  row F-2
        ldi   r5, 0xB0                      ; q1  command 1011
        ldi   r4, 0x30                      ; q2
        set   MB                            ; q3  frame next row
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0  row F-1 (MB stays 1: big)
        nop                                 ; q1
        nop                                 ; q2
        outb  r5                            ; q3  command
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0  row F
        outb  r0                            ; q1  A3-A0
        swap  r0                            ; q2
        outb  r0                            ; q3  A7-A4
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        outb  r1                            ; q1  A11-A8
        swap  r1                            ; q2
        outb  r1                            ; q3  A15-A12
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        outb  r2                            ; q1  A19-A16
        swap  r2                            ; q2
        outb  r2                            ; q3  A23-A20
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        outb  r3                            ; q1  A27-A24
        swap  r3                            ; q2
        outb  r3                            ; q3  A31-A28
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        outb  r4                            ; q1  idle 0011
        clr   MB                            ; q2
        swap  r3                            ; q3  restore
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        swap  r2                            ; q1
        swap  r1                            ; q2
        swap  r0                            ; q3
                                            ; falls into wait0 at q4

; ---------------------------------------------------------------- thread 0: wait for a byte
wait0:  clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        xori  r7, 0xFF                      ; q1  mask 0xF000 for byte 0
        ldi   r6, 8                         ; q2  sentinel
        nop                                 ; q3
wait:   clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        nop                                 ; q1
        nop                                 ; q2
        bfe   wait                          ; q3
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        pop   r4                            ; q1  (a byte is there: never blocks)
        mov   r5, r4                        ; q2
        andi  r5, 0xF0                      ; q3
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        swap  r5                            ; q1  r5 = b[7:4] << 12
        andi  r4, 0x0F                      ; q2
        add   r4, r4                        ; q3
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        add   r4, r4                        ; q1
        add   r4, r4                        ; q2
        add   r4, r4                        ; q3  r4 = b[3:0] << 4
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        or    r4, r5                        ; q1  r4 = f(b)
        mov   r5, r4                        ; q2
        xor   r5, r0                        ; q3  against the same byte of the previous address
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        and   r5, r7                        ; q1  byte 0: bits 7:4 only (A7-A4)
        neg   r5                            ; q2  C = differs
        rcr   r6                            ; q3  C = sentinel out after byte 3
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        mov   r0, r1                        ; q1  rotate (flags: Z only)
        mov   r1, r2                        ; q2
        mov   r2, r3                        ; q3
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        mov   r3, r4                        ; q1
        ori   r7, 0xFF                      ; q2  mask 0xF0FF for bytes 1..3
        bcc   wait                          ; q3  next byte
; all 4 bytes in: r6[15:12] = byte 3, 2, 1, 0 differ
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        swap  r6                            ; q1  r6[7:4] = d3 d2 d1 d0
        cmpi  r6, 0x40                      ; q2
        bcc   n8                            ; q3  bits 31:16 differ
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        cmpi  r6, 0x20                      ; q1
        bcc   n4                            ; q2  bits 15:8 differ
        cmpi  r6, 0x10                      ; q3
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        bcc   n2                            ; q1  bits 7:4 differ
; 1 nibble (bits 31:4 equal), entered at q2
        ldi   r5, 0x80                      ; q2  command 1000
        set   MB                            ; q3  frame next row
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0  row F-1
        clr   MB                            ; q1  small
        ldi   r4, 0x30                      ; q2
        outb  r5                            ; q3  command
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0  row F
        outb  r0                            ; q1  A3-A0
        nop                                 ; q2
        outb  r4                            ; q3  idle 0011
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        nop                                 ; q1
        nop                                 ; q2
        bra   wait0                         ; q3

; ---------------------------------------------------------------- thread 0: 2 nibbles
; entered at q2 (from bcc at q1)
n2:     ldi   r5, 0x90                      ; q2  command 1001
        set   MB                            ; q3  frame next row
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0  row F-1
        clr   MB                            ; q1  small
        ldi   r4, 0x30                      ; q2
        outb  r5                            ; q3  command
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0  row F
        outb  r0                            ; q1  A3-A0
        swap  r0                            ; q2
        outb  r0                            ; q3  A7-A4
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        outb  r4                            ; q1  idle 0011
        swap  r0                            ; q2  restore
        bra   wait0                         ; q3

; ---------------------------------------------------------------- thread 0: 4 nibbles
; entered at q3 (from bcc at q2)
n4:     set   MB                            ; q3  frame next row (row F-2)
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0  row F-1 (MB stays 1: big)
        ldi   r5, 0xA0                      ; q1  command 1010
        ldi   r4, 0x30                      ; q2
        outb  r5                            ; q3  command
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0  row F
        outb  r0                            ; q1  A3-A0
        swap  r0                            ; q2
        outb  r0                            ; q3  A7-A4
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        outb  r1                            ; q1  A11-A8
        swap  r1                            ; q2
        outb  r1                            ; q3  A15-A12
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        outb  r4                            ; q1  idle 0011
        clr   MB                            ; q2
        swap  r1                            ; q3  restore
        clr   AUDCK                         ; q4
        set   AUDCK                         ; q0
        swap  r0                            ; q1
        nop                                 ; q2
        bra   wait0                         ; q3
