; ook.s: Oregon Scientific v3.0 sensor data line (protocol 36, `ook`).
;
; What it does. Thread 0 keys a 433.92 MHz OOK transmitter (K36.1) with
; Oregon Scientific v3.0 frames: 24 one bits of preamble (K36.5), the sync
; bits 0, 1, 0, 1 in that order (K36.6), then the host's N payload bytes,
; each byte LSB first (K36.7), sent once (K36.8), unchanged, with no added
; checksum or post-amble (K36.10). Manchester, normal polarity (K36.2): a 1
; is high then low, a 0 low then high. 1024 bit/s (K36.3): one timer tick
; is one half-bit, HALF = CLK_HZ / 2048 rounded to the nearest cycle, and
; every edge is written in the slot right after a `WAITD 1`, so each pulse
; is exactly one or two half-bits (K36.9: square pulses).
;
; Pins. uo5 (pin 21) only: 1 = carrier on. Low at reset and between frames.
; No other pin is written. The first write of 1 to uo5 is the rising edge
; of the first preamble bit.
;
; Host interface (thread 0). Inbox: N (1..8), then N payload bytes, per
; frame. All N bytes are popped into r0-r3 before the first edge, so a slow
; host can delay a frame but never break one. After the frame's last edge
; the line is held low for GAP half-bits (21, >= 10 ms at every clock),
; then N is pushed to the outbox and the next message is read.
;
; Limits. N outside 1..8 is not supported (TASK.md: never sent). HALF must
; fit 16 bits and leave room for the per-bit code (asserted below).
;
; Facts relied on (TASK.md): K36.1, K36.2, K36.3, K36.5, K36.6, K36.7,
; K36.8, K36.9, K36.10; the decoder notes K36.12, K36.13, K36.14, K36.18.
;
; Registers: r0-r3 payload (byte 0 in r0 bits 7:0, byte 7 in r3 15:8),
; r4 N, r5 bits being sent / scratch, r6 bit count, r7 byte count.

        .equ  CLK_HZ, 60000000
        .equ  HALF, (CLK_HZ + 1024) / 2048          ; half-bit in cycles, rounded
        .equ  GAP, (CLK_HZ / 100 + HALF - 1) / HALF ; 10 ms in half-bits, rounded up
        .equ  TX, 21                                ; uo5
        .assert HALF < 65536, "half-bit does not fit the 16-bit timer"
        .assert HALF >= 100, "half-bit too short for the bit loop"
        .assert GAP * HALF * 100 >= CLK_HZ, "gap below 10 ms"

        clr   TX                ; already 0; writing 0 is harmless
        ldw   r5, HALF
        sett  r5                ; one tick = one half-bit, for good

frame:  pop   r4                ; N
        mov   r7, r4            ; bytes still to pop
        ldi   r6, 8             ; eight slots in the r3:r2:r1:r0 chain
fill:   call  shr8              ; chain >>= 8
        ldi   r5, 0
        cmpi  r7, 0
        beq   nopop
        pop   r5                ; next payload byte
        dec   r7
nopop:  swap  r5
        or    r3, r5            ; into the top byte; byte 0 ends at the bottom
        dec   r6
        bne   fill

        setd  0                 ; re-anchor the tick grid after the host waits
        waitd 1                 ; 0 to 1 tick: the POPs above wait for the host
        ldw   r5, 0xFFFF        ; preamble, first 16 ones
        ldi   r6, 16
        call  send
        ldw   r5, 0x0AFF        ; 8 more ones, then sync 0,1,0,1 (LSB first)
        ldi   r6, 12
        call  send
        mov   r7, r4            ; N payload bytes
bytes:  mov   r5, r0
        ldi   r6, 8
        call  send
        call  shr8
        dec   r7
        bne   bytes

        waitd 1                 ; end of the last bit
        clr   TX                ; after a final 0 this is the last edge
        waitd GAP               ; >= 10 ms low after the last edge
        push  r4                ; N to the outbox
        jmp   frame

; send: r6 bits of r5, LSB first, Manchester, one bit per two ticks.
; The level is written in the slot after each WAITD.
send:   waitd 1
        outr  TX, r5            ; first half: the bit
        xori  r5, 1
        waitd 1
        outr  TX, r5            ; second half: its complement
        shr   r5
        djnz  r6, send
        ret

; shr8: r3:r2:r1:r0 >>= 8 (r3 top byte becomes 0). Uses r5.
shr8:   swap  r0
        andi  r0, 0xFF
        swap  r1
        mov   r5, r1
        andi  r1, 0xFF
        xor   r5, r1
        or    r0, r5
        swap  r2
        mov   r5, r2
        andi  r2, 0xFF
        xor   r5, r2
        or    r1, r5
        swap  r3
        mov   r5, r3
        andi  r3, 0xFF
        xor   r5, r3
        or    r2, r5
        ret
