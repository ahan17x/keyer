; pjon.s: Keyer as a PJON device on a PJDL single-wire bus, mode 1 (T2-39).
;
; What it does. Thread 0 takes host messages from its inbox and sends each as
; one PJON v3.2 packet framed by PJDL mode 1: id, header, length L, the CRC8
; meta CRC of those three, the other bytes as given, then the end CRC (CRC8,
; or CRC32 most significant byte first, as header bit 5 says) over every byte
; before it. If header bit 2 (ACK) is set it then runs the synchronous
; acknowledgement: releases the line, sends keep-busy bits while it listens,
; and if the receiver answers it samples the answer byte. One report per
; message goes to the outbox once its exchange has ended: the answer byte,
; or 0 (no ACK asked, or no answer before the timeout).
;
; Pins. uio4: the PJDL line, push-pull. Driven low from the first
; instructions; high is 1. Released (OEF) only while waiting for the
; synchronous acknowledgement and while the receiver answers. No other pin.
;
; Host interface. Inbox, per message: n (3..21), then n bytes: receiver id,
; header, then the bytes after the meta CRC in wire order (bus ids, sender
; id, port, as the header says), ending with the payload. Bytes after the
; first three are popped one per byte as they are sent, so a message may be
; longer than the 16-byte inbox. Outbox: one byte per message (answer or 0).
;
; Timing. Timer tick = 1 us (CLK_HZ / 1000000 cycles); every edge is placed
; by WAITD on that grid. Before each frame the line is low 1200 us from the
; end of the previous exchange (from reset for the first frame). Frame:
; 3 sync pads (116 us high, 44 us low), then per byte a sync pad and 8 data
; bits of 44 us, LSB first. Each byte's CRC is done during its pad. ACK:
; released at the frame end E; keep-busy bit j high 11 us from E + 26 + 37 j
; while 26 + 37 j < T = 20 L + 13 us; listen 26 us after each. An answer
; (line high while listening): stay released, take its second pad's fall
; F2, sample bit k at F2 + (1.5 + k) x 44 us, drive low again at F2 + 398 us.
;
; Limits. CLK_HZ must be a whole number of MHz from 8 to 255 MHz (one tick
; per microsecond). Packets of at most 27 bytes (n <= 21). Header bits 3, 6, 7
; are sent as given and not acted on. The receiver's answer is not checked
; (any byte is reported). If the host is slower than the line, a pop in a
; pad stretches that pad (the host is expected to keep the inbox filled).
;
; TASK.md facts relied on: KT39.1 (LSB first), KT39.2 (mode 1: 44/116 us),
; KT39.3 (pad tolerance), KT39.4 and KT39.7 (3 sync pads, no preamble),
; KT39.5 (pull-down), KT39.6 (1000 to 1500 us low before a frame),
; KT39.8 to KT39.11 (synchronous acknowledgement, keep-busy bits, timeout
; T = 20 us x L + 13 us, answer 6), KT39.12, KT39.13 (keep-busy bit rises
; from low), KT39.14 (edge tolerance in a byte), KT39.15 (CRC8, poly 0x97),
; KT39.16 (CRC32), KT39.17 to KT39.22 (packet layout, header bits, length
; counts every byte, meta CRC, CRC32 MSB first, end CRC over all before it).

        .equ  CLK_HZ, 60000000
        .equ  TPER, CLK_HZ / 1000000        ; cycles per 1 us tick
        .assert CLK_HZ % 1000000 == 0, "CLK_HZ must be a whole number of MHz"
        .assert TPER >= 8, "needs at least 4 slots per microsecond"
        .assert TPER <= 255, "TPER must fit LDI"
        .equ  LINE, 4                       ; uio4
        .equ  PAD, 116                      ; us, pad high (KT39.2)
        .equ  BIT, 44                       ; us, data bit (KT39.2)
        .equ  GAPCH, 240                    ; gap chunk: 5 x 240 = 1200 us
        .equ  ACKB, 0x04                    ; header bit 2
        .equ  CRC32B, 0x20                  ; header bit 5

; Registers in a frame: r0 byte, r1:r2 CRC (lo:hi), r3 counter, r4 count
; (meta CRC in its high byte until byte 4), r5 = CRC32 flag << 15 | L << 8 |
; header, r6 receiver id (then the keep-busy count), r7 scratch.

start:  clr   LINE
        oen   LINE                          ; drive the line low at once
        ldi   r7, TPER
        sett  r7                            ; 1 us ticks; the first gap counts from here

msg:    pop   r4                            ; n
        pop   r6                            ; receiver id
        pop   r5                            ; header
        mov   r2, r4
        addi  r2, 3                         ; L = n + 2 + 1
        mov   r3, r5
        andi  r3, CRC32B
        beq   len1
        addi  r2, 3                         ; L = n + 2 + 4
len1:   swap  r2
        or    r5, r2                        ; r5 = L << 8 | header
        mov   r1, r6                        ; meta CRC8 (r5 bit 15 still 0): r1 = r2 = 0,
        xor   r1, r6                        ; set from a popped byte so that the timing
        mov   r2, r1                        ; check does not track CRC values bit by bit
        mov   r0, r6
        call  crc
        mov   r0, r5
        call  crc
        swap  r0
        call  crc                           ; r1 = meta CRC
        swap  r1
        addi  r4, -2
        or    r4, r1                        ; r4 = meta << 8 | (n - 2)
        ldi   r1, 0                         ; end CRC: CRC8 starts at 0
        ldi   r2, 0
        mov   r3, r5
        andi  r3, CRC32B
        beq   init8
        ldw   r1, 0xFFFF                    ; CRC32 starts at 0xFFFFFFFF
        ldw   r2, 0xFFFF
        ldw   r3, 0x8000
        or    r5, r3                        ; r5 bit 15: CRC32
init8:  ldi   r3, 5
gap:    waitd GAPCH                         ; timing: the gap counts from the end of the exchange; the report push and the pops of n, id and header wait for the host
        djnz  r3, gap

        ldi   r3, 3                         ; frame initializer: 3 sync pads
sync:   set   LINE
        waitd PAD
        clr   LINE
        waitd BIT
        djnz  r3, sync

        set   LINE                          ; byte 1: receiver id
        mov   r0, r6
        call  crc
        call  bits
        set   LINE                          ; byte 2: header
        mov   r0, r5
        call  crc
        call  bits
        set   LINE                          ; byte 3: length
        mov   r0, r5
        swap  r0
        andi  r0, 0x7F
        call  crc
        call  bits
        set   LINE                          ; byte 4: meta CRC
        mov   r0, r4
        swap  r0
        andi  r4, 0xFF
        call  crc
        call  bits
pay:    set   LINE                          ; bytes 5..: from the inbox
        pop   r0
        call  crc
        call  bits
        djnz  r4, pay

        set   LINE                          ; end CRC
        mov   r3, r5
        shl   r3
        bcc   e8
        not   r1
        not   r2
        mov   r0, r2
        swap  r0
        call  bits                          ; CRC32 bits 31:24
        set   LINE
        mov   r0, r2
        call  bits                          ; 23:16
        set   LINE
        mov   r0, r1
        swap  r0
        call  bits                          ; 15:8
        set   LINE
e8:     mov   r0, r1                        ; CRC8, or CRC32 bits 7:0
        mov   r2, r5                        ; in this pad: keep-busy bits = #{j : 37 j < 20 L - 13}
        swap  r2
        andi  r2, 0x1F                      ; L
        mov   r7, r2
        shl   r7
        shl   r7                            ; 4 L
        mov   r2, r7
        shl   r2
        shl   r2
        add   r2, r7                        ; 20 L
        addi  r2, -13
        ldi   r6, 0
kc:     inc   r6
        cmpi  r2, 38
        bcs   kd
        addi  r2, -37
        bra   kc                            ; bound 15
kd:     call  bits                          ; returns at the frame end E

        mov   r3, r5
        andi  r3, ACKB
        bne   ack
        clr   LINE                          ; no ACK asked: the exchange ends at E
        ldi   r0, 0
        bra   done

ack:    oef   LINE                          ; release for 26 us
        set   LINE                          ; keep-busy level, applied by OEN
        mov   r4, r6
        waitd 26
kb:     oen   LINE                          ; keep-busy bit rises at E + 26 + 37 j
        dec   r4                            ; Z: this is the last one (kept to bne)
        waitd 11
        oef   LINE                          ; and falls 11 us later
        ldi   r3, 26
lis:    bp1   LINE, got                     ; listen 26 us, a poll per microsecond
        waitd 1
        djnz  r3, lis
        bne   kb
        clr   LINE                          ; no answer: the exchange has ended
        oen   LINE
        ldi   r0, 0
        bra   done

got:    ldi   r3, TPER                      ; the receiver drives: pad 1 is up
        wtf   LINE                          ; pad 1 falls
        wtr   LINE                          ; pad 2 rises
        wtf   LINE                          ; pad 2 falls: F2
        sett  r3                            ; tick grid from F2
        waitd 22
        ldi   r4, 8
samp:   waitd BIT                           ; F2 + (1.5 + k) x 44 us
        rdc   LINE
        rcr   r0
        djnz  r4, samp
        waitd 24                            ; F2 + 398 us: the receiver stopped at 396
        clr   LINE
        oen   LINE                          ; drive low again: the exchange has ended
        swap  r0
        andi  r0, 0xFF
done:   push  r0
        jmp   msg

; crc: r1:r2 ^= r0[7:0], then 8 reflected shifts; poly 0xEDB88320 if r5
; bit 15, else 0x97 (r2 stays 0). Uses r3, r7.
crc:    mov   r7, r0
        andi  r7, 0xFF
        xor   r1, r7
        ldi   r3, 8
crcl:   shr   r2
        rcr   r1
        bcc   crcn
        mov   r7, r5
        shl   r7
        bcc   crc8
        ldw   r7, 0xEDB8
        xor   r2, r7
        ldw   r7, 0x8320
        xor   r1, r7
        bra   crcn
crc8:   xori  r1, 0x97
crcn:   djnz  r3, crcl
        ret

; bits: called just after the pad rose; ends the pad 116 us after the
; previous byte's end, sends r0[7:0] LSB first, returns at the byte's end.
bits:   waitd PAD                           ; timing: the payload byte is popped in this pad; the host keeps the inbox filled
        clr   LINE
        ldi   r3, 8
bitl:   shr   r0
        waitd BIT
        wrc   LINE
        djnz  r3, bitl
        waitd BIT
        ret
