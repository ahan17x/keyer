; dmx512.s -- Keyer as a DMX512 (DMX512-A) controller, one packet per host message.
;
; What it does: thread 0 drives the DMX data line at logic level. At reset it
;   raises the line to mark (first instruction), holds mark for IDLE_BITS bit
;   times (100 us), then for every host message sends one packet:
;   BREAK (low, BREAK_BITS = 44 bits = 176 us), MAB (mark, MAB_BITS = 4 bits =
;   16 us), slot 0 = the start code, slots 1..N = the data, then mark. A slot
;   is start bit 0, eight data bits LSB first, two stop bits 1, no parity
;   (KT10.2); slots follow each other with no extra mark. If a packet is
;   shorter than B2B_BITS = 304 bit times (1216 us) from BREAK to BREAK, the
;   line waits at mark before the next BREAK (KT10.9). Each message is sent
;   once; after the last the line stays at mark (no refresh, KT10.10 not asked).
;
; Pins: uo5 (pin index 21) = DMX data line, mark 1, BREAK and start bits 0
;   (KT10.3). No other pin is used.
;
; Host interface: thread 0's inbox, messages back to back:
;   N low byte, N high byte (N = 1..512), start code (sent as given, KT10.5),
;   then N slot values. Bytes are taken as they are sent (one POP per slot,
;   during the last stop bit), so a 512-slot packet streams through the
;   16-entry inbox. The outbox is not used. Thread 1 is not used.
;
; Timing: thread 0's timer ticks once per bit, BIT = CLK_HZ / 250000 cycles
;   (KT10.1: 240 at 60 MHz, 200 at 50 MHz, 48 at 12 MHz). Every edge is written
;   one slot after a WAITD, so all edges of a packet sit on the tick grid and
;   every edge in a slot is a whole number of bits after its start edge.
;   Each slot begins with SETD 0 / WAITD 1, which re-aligns to the grid if the
;   inbox was empty (the slot then starts a whole tick later; the stop mark is
;   longer, never the bits shorter).
;   BREAK 176 us (in 92..1000, KT10.6), MAB 16 us (in 12..1000, KT10.7),
;   mark between slots 0 us, BREAK to BREAK >= 1216 us (>= 1204, KT10.9).
;
; Limits: N is not checked (0 is taken as 65536); CLK_HZ must be a multiple of
;   250000 for an exact bit (60, 50 and 12 MHz are); BIT must be at least about
;   16 cycles (the bit loop is 4 slots). The 1216 us BREAK-to-BREAK padding is
;   counted from the nominal packet length; a starved inbox only adds time.
;
; Facts relied on (TASK.md): KT10.1 (250000 baud), KT10.2 (slot format),
;   KT10.3 (line levels), KT10.4 (packet order), KT10.5 (start codes),
;   KT10.6 (BREAK >= 92 us), KT10.7 (MAB >= 12 us), KT10.8 (bit 3.92..4.02 us),
;   KT10.9 (BREAK to BREAK >= 1204 us), KT10.10 (mark up to 1 s, refresh not
;   asked), KT10.11 and KT10.12 (sigrok uart + dmx512 decoding).

        .equ CLK_HZ, 60000000
        .equ BAUD, 250000
        .equ BIT, CLK_HZ / BAUD             ; cycles per bit = timer period
        .equ DMX, 21                        ; uo5
        .equ IDLE_BITS, 25                  ; 100 us of mark after reset
        .equ BREAK_BITS, 44                 ; 176 us
        .equ MAB_BITS, 4                    ; 16 us
        .equ B2B_BITS, 304                  ; 1216 us BREAK to BREAK
        ; a packet of M slots, unstarved, is BREAK_BITS + MAB_BITS + 11 M bits
        ; from its BREAK to the next BREAK; pad = PAD_BASE - 11 M when positive
        .equ PAD_BASE, B2B_BITS - BREAK_BITS - MAB_BITS

        .assert BIT * BAUD == CLK_HZ
        .assert BIT >= 16
        .assert BIT < 65536
        .assert PAD_BASE > 0
        .assert PAD_BASE - 22 <= 255

; registers: r0 scratch, r1 byte being sent, r2 bit counter, r3 slots left,
;            r4 N high byte, r5 11 * M, r7 pad bits
reset:
        set     DMX                         ; mark at once (reset leaves uo5 at 0)
        ldw     r0, BIT
        sett    r0                          ; one tick per bit, NOW = DEADLINE = 0
        waitd   IDLE_BITS                   ; mark before the first BREAK

packet:
        pop     r3                          ; N low
        pop     r4                          ; N high
        swap    r4
        or      r3, r4                      ; r3 = N
        inc     r3                          ; r3 = M = N + 1 slots (start code + data)
        mov     r5, r3                      ; r5 = 11 M = 8 M + 2 M + M
        shl     r5
        add     r5, r3                      ; 3 M
        shl     r5
        shl     r5                          ; 12 M
        sub     r5, r3                      ; 11 M
        ldw     r7, PAD_BASE
        sub     r7, r5                      ; pad = PAD_BASE - 11 M
        bcs     nopad
        bne     havepad
nopad:
        ldi     r7, 0
havepad:
        pop     r1                          ; start code
        setd    0
        waitd   1                           ; align to the tick grid
        clr     DMX                         ; BREAK
        waitd   BREAK_BITS
        set     DMX                         ; MAB
        waitd   MAB_BITS - 1                ; the slot's SETD 0 / WAITD 1 is the last MAB bit

slot:
        setd    0
        waitd   1                           ; on the grid: 11 bits after the last start
        clr     DMX                         ; start bit
        ldi     r2, 8
bit:
        shr     r1                          ; C = next data bit, LSB first
        waitd   1
        wrc     DMX
        djnz    r2, bit
        waitd   1
        set     DMX                         ; stop bits
        waitd   1                           ; second stop bit
        dec     r3
        beq     done
        pop     r1                          ; next slot value (waits if the inbox is empty)
        bra     slot

done:
        cmpi    r7, 0
        beq     packet
padloop:
        waitd   1                           ; mark until BREAK to BREAK >= B2B_BITS
        dec     r7
        bne     padloop                     ; bound 255
        jmp     packet
