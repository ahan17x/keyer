; cec.s: HDMI-CEC initiator (Keyer firmware, thread 0).
;
; What it does. Sends the frames the host gives it on the CEC line: a start
; bit, then per block 8 data bits MSB first, EOM (1 only in the last block)
; and an ACK bit sent as a 1 and sampled 1.05 ms after its falling edge. A
; direct block is acknowledged when a follower holds the ACK bit low; a
; broadcast block (header low nibble 0xF) is rejected when one does. A block
; not acknowledged (or rejected) ends the frame: nothing more of it is sent,
; no retry.
;
; Pin. CEC = uio4 (pin 4), open drain (OD 4 first, before anything else;
; the line is never driven high, PP and OEN are never used). It is only
; ever driven low for the start bit and the data/EOM/ACK bits.
;
; Host interface (thread 0).
;   Inbox, per frame: N (1..16), then the N bytes, header first. Bytes are
;   popped as they are sent (N and header before the signal-free wait, each
;   later byte after the previous block's ACK), so a 17-byte frame fits.
;   Outbox, one status byte per frame, pushed after the last ACK sample
;   (1.05 ms after the last falling edge), before the next start bit:
;     N (0x01..0x10)  all blocks acknowledged (broadcast: accepted);
;     0x80 | k        block k (from 1) not acknowledged / rejected; the
;                     frame's remaining bytes are popped and dropped.
;
; Timing. One timer tick = 0.05 ms (TICK = CLK_HZ / 20000 cycles); every edge
; lands on the tick grid through WAITD:
;   start bit  low 74 ticks (3.70 ms), fall to fall 90 (4.50 ms)   K30.3
;   bit 0      low 30 ticks (1.50 ms), fall to fall 48 (2.40 ms)   K30.4, K30.6
;   bit 1      low 12 ticks (0.60 ms), fall to fall 48              K30.5, K30.6
;   ACK sample 21 ticks (1.05 ms) after the ACK bit's fall           K30.8
;   first start bit 368 ticks (18.4 ms) after the firmware starts;
;   later start bits 400 ticks (20.0 ms) after the previous frame's last
;   falling edge (2.4 ms bit + 16.8 ms signal-free time + 0.8 ms)    K30.9
; Each bit's work is done in the common 16-tick tail of the bit period
; (from tick 32 to 48), so the edges do not depend on the code path.
;
; Limits. CLK_HZ a multiple of 20000 gives exact times (others round the
; tick to the nearest cycle); TICK must fit 16 bits and the loops need
; about 12 slots per tick (500 kHz is the slowest clock checked). If the
; host is late with a frame's bytes, the start bit or the bit that needs the
; byte is late by as much. No arbitration (K30.14), no retry (K30.11),
; the line is not read except at the ACK sample.
;
; Facts relied on: K30.1 (wired-AND, open drain), K30.2 (frame, block,
; EOM, ACK, ping), K30.3, K30.4, K30.5, K30.6 (bit timing), K30.7 (ACK
; sent as 1; direct 0 = ACK, broadcast 0 = reject), K30.8 (sample at
; 1.05 ms), K30.9 (signal-free time), K30.10 (1 to 16 blocks), K30.11
; (a refused block ends the frame), K30.12 (header layout), K30.14.
;
; Registers: r0 byte being sent, r1 blocks left (incl. this one), r2 block
; number k, r3 bit counter, r4 1 if broadcast, r5 scratch, r6 N, r7 tick.

        .equ CLK_HZ, 60000000
        .equ CEC, 4
        .equ TICK, (CLK_HZ + 10000) / 20000     ; 0.05 ms in cycles
        .assert TICK >= 25, "CLK_HZ too low for the bit loop (500 kHz minimum)"
        .assert TICK <= 65535, "CLK_HZ too high for a 16-bit timer period"
        .equ T_START_LOW, 74            ; 3.70 ms
        .equ T_ZERO_LOW, 30             ; 1.50 ms
        .equ T_ONE_LOW, 12              ; 0.60 ms
        .equ T_SAMPLE, 21               ; 1.05 ms
        .equ T_COMMON, 32               ; every bit's work point: 1.60 ms
        .equ T_TAIL, 16                 ; common point to next fall: 0.80 ms
        .equ T_GAP, 400 - T_COMMON      ; last fall + 20.0 ms = next start bit

reset:  od    CEC                       ; release the line, no edge
        ldw   r7, TICK
        sett  r7                        ; deadline = 0 at the firmware's start
next:   pop   r6                        ; N
        pop   r0                        ; header
        waitd 255                       ; timing: the host supplies the frame; pops wait for it
        waitd T_GAP - 255
frame:  clr   CEC                       ; start bit falls
        mov   r1, r6
        ldi   r2, 0
        mov   r4, r0
        andi  r4, 15
        xori  r4, 15                    ; Z = broadcast
        ldi   r4, 0
        bne   direct
        ldi   r4, 1
direct: waitd T_START_LOW
        set   CEC
        .assert 90 - T_START_LOW == T_TAIL, "start bit rise is its common point"
block:  inc   r2                        ; k
        swap  r0                        ; byte to bits 15:8
        ldi   r3, 8
bits:   shl   r0                        ; C = next data bit, MSB first
        call  bit
        djnz  r3, bits
        cmpi  r1, 2                     ; C = 1 in the last block: EOM
        call  bit
        call  ack                       ; r5 = line level at the sample
        xor   r5, r4
        bne   fail
        dec   r1
        beq   done
        pop   r0                        ; next block's byte
        bra   block
done:   push  r6                        ; all N blocks acknowledged
        bra   next
fail:   mov   r5, r2
        ori   r5, 0x80
        push  r5                        ; 0x80 | k
drop:   dec   r1
        beq   next
        pop   r5                        ; drop the frame's remaining bytes
        bra   drop                      ; bound 15

; bit: send one bit, C = its value. Entry 16 ticks before its fall (the
; previous bit's common point); returns at this bit's common point.
bit:    waitd T_TAIL                    ; timing: a block's byte is popped from the host before its first bit
        clr   CEC
        bcs   one
        waitd T_ZERO_LOW
        set   CEC
        waitd T_COMMON - T_ZERO_LOW
        ret
one:    waitd T_ONE_LOW
        set   CEC
        waitd T_COMMON - T_ONE_LOW
        ret

; ack: send the ACK bit as a 1 and sample it at 1.05 ms: r5 = level.
ack:    waitd T_TAIL
        clr   CEC
        waitd T_ONE_LOW
        set   CEC
        waitd T_SAMPLE - T_ONE_LOW
        inr   r5, CEC
        waitd T_COMMON - T_SAMPLE
        ret
