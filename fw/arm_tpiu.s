; arm_tpiu.s: Keyer as an ARM TPIU with its formatter on, sending trace on
; the Serial Wire Output pin in NRZ (UART) mode (TASK T2-30).
;
; What it does. Thread 0 reads trace records from its inbox and wraps them in
; CoreSight formatter frames of 16 bytes (KT30.1 to KT30.5), each frame
; preceded by a full sync FF FF FF 7F (KT30.6, KT30.10). The frames are sent
; LSB first as 8N1 UART bytes at 115200 baud (KT30.12, KT30.14, KT30.17,
; KT30.18). No halfword syncs (KT30.7).
;   - Even bytes 0..14: an ID ((id << 1) | 1) or data bits 7:1; byte 15 holds
;     the aux bits (bit j for byte 2j: an ID's delay flag or a data byte's
;     bit 0) (KT30.1).
;   - An ID change that would fall on an odd byte is sent as the ID with aux 1
;     in the even byte before it, followed by the old ID's last byte (KT30.2).
;     An ID in byte 14 has aux 0 and applies from the next frame (KT30.3).
;     Every ID is followed by at least one data byte for it (KT30.4; records
;     have 1 to 8 bytes). Consecutive records of one ID share the ID byte.
;   - Byte 0 of a trace's first frame is its first record's ID, aux 0 (KT30.11).
;   - Flush (host 0x00 in the ID place): the frame is completed with the null
;     ID (byte 0x01) and 0x00 data (KT30.9, KT30.15), delayed if it falls on
;     an odd byte; a trace that fills its frame exactly gets no padding. The
;     next trace starts with a sync and a new frame. IDs on the line are the
;     host's and 0x00 only (KT30.8). Checked against the example of KT30.16.
;
; Pins. TRACESWO = uo5 (pin index 21), push-pull, idle high. No other pin.
;   The first instruction raises the line; the first start bit comes at least
;   3 bit periods later.
;
; Line timing. Bit period BITP = round(CLK_HZ / 115200) cycles (521 at 60 MHz,
;   434 at 50 MHz, 260 at 30 MHz; KT30.13: the SWO clock is an integer
;   division). Every edge is on the thread-0 timer grid (one tick per bit):
;   each edge of a byte is a whole number of bit periods after its start edge
;   (the slot phase gives at most 1 cycle of jitter for odd BITP), and each
;   start bit follows the previous stop bit at the next tick (no idle inside a
;   frame; one bit of idle at most if the preparation of a byte ever overran
;   the stop bit, which the code does not: at most about 40 slots against
;   BITP / 2 = 130 at 30 MHz).
;
; Host interface (thread 0 inbox): records "ID n d1 .. dn", ID 0x01..0x6F,
;   n 1..8; a 0x00 in an ID place ends (flushes) the trace. The outbox is not
;   used. Only thread 0 runs.
;
; Limits. IDs must be 0x01..0x6F and n 1..8 (not checked). An empty trace
;   (0x00 right after a flush) sends nothing. If a trace's last frame holds
;   14 bytes, byte 14 is the null ID 0x01 (no room for its 0x00 data).
;   CLK_HZ / 115200 must give a period of 64 to 65535 cycles.
;
; Registers: r0 byte to send (tx), r1 token T1, r2 token from gettok (T2),
;   r3 data bytes left in the record, r4 last ID byte issued (0 = none),
;   r5 even positions left in the frame (8..1), r6 scratch, r7 aux bits.
; Tokens: data = 0x00dd, ID = 0x01ii (ii = the ID byte), flush = 0x0201.

        .equ  CLK_HZ, 60000000
        .equ  BAUD, 115200
        .equ  BITP, (CLK_HZ + BAUD / 2) / BAUD
        .assert BITP >= 64, "clock too slow for 115200 baud"
        .equ  SWO, 21                   ; uo5

reset:  set   SWO                       ; line idle high (first change: a rise)
        ldw   r6, BITP
        sett  r6                        ; one tick per bit
        waitd 2                         ; at least 2 bit periods before a start bit
        ldi   r3, 0

trace:  ldi   r4, 0                     ; no ID issued yet in this trace
        call  gettok
        mov   r1, r2
        mov   r6, r1
        swap  r6
        andi  r6, 0xFF
        cmpi  r6, 1
        bne   trace                     ; not an ID: empty trace (flush), skip

frame:  ldi   r0, 0xFF                  ; full sync FF FF FF 7F
        call  tx
        ldi   r0, 0xFF
        call  tx
        ldi   r0, 0xFF
        call  tx
        ldi   r0, 0x7F
        call  tx
        ldi   r5, 8
        ldi   r7, 0

even:   mov   r6, r1                    ; classify T1
        swap  r6
        andi  r6, 0xFF
        beq   edata
        cmpi  r6, 1
        bne   eflush

eid:    mov   r0, r1                    ; ID, aux 0: applies to the next byte
        clc
        rcr   r7
        call  tx
        call  gettok                    ; its first data byte
        mov   r1, r2
        cmpi  r5, 1
        beq   last                      ; ID in byte 14: applies from the next frame
        mov   r0, r1                    ; odd byte: data of the new ID
        call  tx
        call  gettok
        mov   r1, r2
        jmp   next

edata:  cmpi  r5, 1
        beq   edata14
        call  gettok                    ; T2
        mov   r6, r2
        swap  r6
        andi  r6, 0xFF
        beq   dd
        cmpi  r6, 1
        bne   dflush
        mov   r0, r2                    ; data then ID: ID with aux 1 (delayed)
        setc
        rcr   r7
        call  tx
        mov   r0, r1                    ; odd byte: still the old ID's
        call  tx
        call  gettok
        mov   r1, r2
        jmp   next

dd:     mov   r0, r1                    ; data, data
        shr   r0                        ; C = bit 0 -> aux
        rcr   r7
        shl   r0                        ; bits 7:1, bit 0 = 0
        call  tx
        mov   r0, r2
        call  tx
        call  gettok
        mov   r1, r2
        jmp   next

dflush: ldi   r0, 0x01                  ; data then flush: null ID, delayed
        setc
        rcr   r7
        call  tx
        mov   r0, r1
        call  tx
        ldi   r1, 0x01                  ; T1 = flush
        ldih  r1, 0x02
        jmp   pad

edata14: mov  r0, r1                    ; data in byte 14
        shr   r0
        rcr   r7
        shl   r0
        call  tx
        call  gettok
        mov   r1, r2
        jmp   last

eflush: ldi   r0, 0x01                  ; flush at an even byte: null ID, aux 0
        clc
        rcr   r7
        call  tx
        cmpi  r5, 1
        beq   last
        ldi   r0, 0x00                  ; its 0x00 data
        call  tx
pad:    dec   r5                        ; the rest of the frame: null data 0x00
        beq   last
        ldi   r0, 0x00
        clc
        rcr   r7
        call  tx
        cmpi  r5, 1
        beq   last
        ldi   r0, 0x00
        call  tx
        jmp   pad

next:   dec   r5
        bne   even

last:   swap  r7                        ; aux bits 15:8 -> 7:0
        mov   r0, r7
        call  tx
        mov   r6, r1                    ; T1 a flush: the trace is done
        swap  r6
        andi  r6, 0xFF
        cmpi  r6, 2
        beq   trace
        jmp   frame

; gettok: next token of the record stream in r2. Uses r3, r4. Blocks on the
; inbox (only at the start of a trace in practice: the host refills it far
; faster than the line drains it).
gettok: cmpi  r3, 0
        beq   gnew
        dec   r3
        pop   r2                        ; data byte
        ret
gnew:   pop   r2                        ; ID or flush
        cmpi  r2, 0
        beq   gflush
        shl   r2
        ori   r2, 1                     ; ID byte
        pop   r3                        ; count n
        cmp   r2, r4
        beq   gsame                     ; same ID as the last one: share it
        mov   r4, r2
        ldih  r2, 0x01
        ret
gsame:  dec   r3
        pop   r2
        ret
gflush: ldi   r4, 0
        ldi   r2, 0x01
        ldih  r2, 0x02
        ret

; tx: send r0[7:0] as start, 8 data bits LSB first, stop. Returns with the
; stop bit on the line; the next tx starts at the tick that ends it (or at
; the next tick if called later). Uses r0 and the flags.
tx:     ldih  r0, 0x01                  ; bit 8 = stop bit, then the word is 0
        setd  0
        waitd 1                         ; start bit on the next tick
        clc
        wrc   SWO
txb:    waitd 1
        shr   r0                        ; C = next bit (data, then stop)
        wrc   SWO
        bne   txb
        ret
