; ds2408.s: thread 0 is a Maxim DS2408 1-Wire slave (T2-54), standard speed.
;
; What it does. Answers every bus reset with a presence pulse, then takes a
; ROM command: Skip ROM (CCh), Read ROM (33h: sends the 8 ROM bytes 29h,
; serial[0..5], CRC-8) or Match ROM (55h + 64 bits; on a mismatch it goes
; silent until the next reset and takes nothing from the inbox). Then it
; takes Channel-Access Read (F5h) and sends the n PIO samples the host gave
; it, one byte per 8 read slots, least significant bit first. Any other
; command byte: silent until the next reset.
;
; Pin. uio4 only: the 1-Wire line, open drain (OD 4), wired-AND with the
; master and the pull-up (KT54.17). The firmware only ever pulls it low or
; releases it; it stays released from reset until the master's first reset.
;
; Host interface. Inbox of thread 0: first the 6 serial bytes, least
; significant byte first (popped at start, before the first reset), then per
; Channel-Access Read addressed to this device: n (1..8) and the n sample
; bytes. Outbox: not used. Thread 1: not used.
;
; Bit level. Every slot goes through `touch`: on the master's fall the line
; is pulled low at once if the bit to send is 0 (WTF then WRC: one slot from
; the observed fall to the pin write), released 30 us after the fall, and
; the line is sampled just before (30 us: write slots, KT54.12). A slot sent
; as 1 never drives the line, so listening is sending FFh. A low longer than
; RST_US is taken as a reset (master lows are at most 120 us, a reset at
; least 480 us, KT54.10, KT54.19); presence falls 30 us after the release
; and lasts 120 us (15..60 us and 60..240 us, KT54.11, KT54.20).
;
; Timer: one tick per microsecond, TICK = CLK_HZ / 1000000 cycles, set once.
;
; Limits. CLK_HZ from 2 MHz up (fall to pull-low is about 6 cycles and must
; land inside the master's 6 us low); CLK_HZ that is not a multiple of 1 MHz
; makes the microsecond tick slightly long or short (rounded down). The
; inbox must hold the next sample byte when its first read slot comes (the
; host queues them ahead). n must be 1..8 (no CRC16 after 32 samples,
; KT54.9). Standard speed only; no overdrive, no other ROM or function
; commands (Search ROM, Resume, Conditional Search are not answered).
;
; Facts relied on: KT54.1-6 (ROM layout, family 29h, CRC-8 X8+X5+X4+1, LSB
; first, test vector 02 1C B8 01 00 00 00 -> A2), KT54.8 (Match ROM
; mismatch: silent), KT54.9 (n bytes then reset), KT54.10 (reset low),
; KT54.11-13 (presence, read and write slot timing), KT54.16, KT54.17 (open
; drain wired-AND), KT54.18 (AN126 master timing), KT54.19, KT54.20
; (presence at exactly 60 us not seen), KT54.21 (decoder output).
;
; Registers: r4..r7 hold the ROM, two bytes each, first byte in the low
; half: r4 = 29h | s0<<8, r5 = s1 | s2<<8, r6 = s3 | s4<<8, r7 = s5 | crc<<8.
; r0 bits to send, r1 bit count, r2 byte count / scratch, r3 bits received.

        .equ CLK_HZ, 60000000
        .equ OW, 4                      ; uio4, the 1-Wire line
        .equ TICK, CLK_HZ / 1000000     ; timer period: 1 us
        .equ SAMPLE_US, 30              ; slot: release a read 0 / sample a write
        .equ RST_US, 200                ; low longer than this from the slot sample is a reset
        .equ RSTI_US, 200               ; same, measured from the fall while idle
        .equ PD_WAIT_US, 30             ; presence: fall after the master's release
        .equ PD_LOW_US, 120             ; presence: low time
        .assert CLK_HZ >= 2000000, "needs CLK_HZ >= 2 MHz: the pull-low must land in the master's 6 us"
        .assert TICK < 65536, "timer period must fit 16 bits"

start:
        od      OW                      ; open drain, released: no edge
        ldw     r2, TICK
        sett    r2                      ; 1 us tick from here on

; ---- ROM: 29h, 6 serial bytes from the inbox, CRC-8 of those 7 bytes
        ldi     r3, 0                   ; CRC register
        ldi     r0, 0x29
        call    crc8
        pop     r4                      ; s0
        mov     r0, r4
        call    crc8
        swap    r4
        ori     r4, 0x29                ; r4 = 29h | s0<<8
        pop     r5                      ; s1
        mov     r0, r5
        call    crc8
        pop     r6                      ; s2
        mov     r0, r6
        call    crc8
        swap    r6
        or      r5, r6                  ; r5 = s1 | s2<<8
        pop     r6                      ; s3
        mov     r0, r6
        call    crc8
        pop     r7                      ; s4
        mov     r0, r7
        call    crc8
        swap    r7
        or      r6, r7                  ; r6 = s3 | s4<<8
        pop     r7                      ; s5
        mov     r0, r7
        call    crc8
        swap    r3
        or      r7, r3                  ; r7 = s5 | crc<<8

; ---- idle: silent, waiting for a reset (a low longer than RSTI_US)
idle:
        wtf     OW
        setd    RSTI_US
        wt1t    OW
        bcc     idle                    ; released in time: a slot, not ours

; ---- reset: wait for the master's release, then the presence pulse
reset:
        wt1     OW
        setd    0
        waitd   PD_WAIT_US
        clr     OW                      ; presence: fall
        waitd   PD_LOW_US
        set     OW                      ; presence: rise

; ---- ROM command
        call    rxbyte
        swap    r3
        andi    r3, 0xFF
        cmpi    r3, 0xCC
        beq     function
        cmpi    r3, 0x33
        beq     readrom
        cmpi    r3, 0x55
        bne     idle

; Match ROM: compare 64 bits, 16 at a time; first difference -> silent
        ldw     r0, 0xFFFF
        ldi     r1, 16
        call    touch
        cmp     r3, r4
        bne     idle
        ldw     r0, 0xFFFF
        ldi     r1, 16
        call    touch
        cmp     r3, r5
        bne     idle
        ldw     r0, 0xFFFF
        ldi     r1, 16
        call    touch
        cmp     r3, r6
        bne     idle
        ldw     r0, 0xFFFF
        ldi     r1, 16
        call    touch
        cmp     r3, r7
        bne     idle
        bra     function

; Read ROM: send the 8 ROM bytes
readrom:
        mov     r0, r4
        ldi     r1, 16
        call    touch
        mov     r0, r5
        ldi     r1, 16
        call    touch
        mov     r0, r6
        ldi     r1, 16
        call    touch
        mov     r0, r7
        ldi     r1, 16
        call    touch

; ---- function command: only Channel-Access Read F5h
function:
        call    rxbyte
        swap    r3
        andi    r3, 0xFF
        cmpi    r3, 0xF5
        bne     idle
        pop     r2                      ; n samples
sample:
        pop     r0                      ; next sample
        ldi     r1, 8
        call    touch
        djnz    r2, sample              ; bound 8
        jmp     idle                    ; the master resets next

; ---- rxbyte: listen to one byte; it lands in r3[15:8] (the caller does
; SWAP and ANDI to get it in r3[7:0]); clobbers r0, r1
rxbyte:
        ldi     r0, 0xFF
        ldi     r1, 8
        ; fall through, returns through touch's RET
; ---- touch: r1 slots; sends r0 LSB first (1 = do not drive), receives
; into r3 from bit 15 down. A reset seen in a slot goes to `reset`.
touch:
        shr     r0                      ; C = bit to send
        wtf     OW                      ; master's fall
        wrc     OW                      ; 0: pull low now; 1: stay released
        setd    0
        waitd   SAMPLE_US
        rdc     OW                      ; C = line at 30 us
        set     OW                      ; release (read 0 ends here)
        rcr     r3                      ; received bit -> r3[15]
        setd    RST_US
        wt1t    OW                      ; line back high, or a reset
        bcs     reset
        djnz    r1, touch               ; bound 16
        ret

; ---- crc8: r3 = CRC-8 (X8+X5+X4+1, reflected 8Ch) of r3 and byte r0
; clobbers r0, r1, r2
crc8:
        ldi     r1, 8
crc8_bit:
        mov     r2, r3
        xor     r2, r0
        shr     r3
        shr     r2                      ; C = feedback bit
        bcc     crc8_nofb
        xori    r3, 0x8C
crc8_nofb:
        shr     r0
        djnz    r1, crc8_bit            ; bound 8
        ret
