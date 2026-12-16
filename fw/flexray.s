; flexray.s: FlexRay channel A transmitter (TASK.md, protocol 2).
;
; What it does. Thread 0 reads frame commands from its inbox and sends each
; as one FlexRay frame on channel A at 2.5 Mbit/s, NRZ, MSB first:
; TSS (4 bits LOW), FSS (1 HIGH bit), then for each of the 5 header bytes,
; the 2L payload bytes and the 3 frame CRC bytes a BSS (HIGH, LOW) and the
; 8 bits, then FES (LOW, HIGH). TxEN goes LOW at the start of the TSS and
; HIGH at the end of the FES's second bit. The frame CRC (24 bits, polynomial
; 0x5D6DCB, initial value 0xFEDCBA, over the header and payload bits in wire
; order) is computed one bit at a time while the bytes are on the wire.
; After each frame (TxEN HIGH again) L is pushed to the outbox. Frames are
; separated by at least 12 bits of idle.
;
; Pins. TxD = uo5 (pin 21), TxEN = uo6 (pin 22, active LOW), push-pull.
; Both are set HIGH by the first two instructions (cycles 0 and 2). TxD is
; driven LOW one tick or less before TxEN falls (RxD stays HIGH while TxEN
; is HIGH), so the TSS starts with TxEN's falling edge. No other pin is used.
;
; Host interface. Thread 0's inbox: frame commands back to back, each the
; five header bytes exactly as they go on the wire (byte 2 bits 7:1 = L),
; then 2L payload bytes. The header CRC is the host's; bytes go out
; unchanged. Outbox: one byte, L, per frame sent, pushed after TxEN rises.
;
; Timing. One bit = CLK_HZ / 2500000 cycles (24 at 60 MHz, 20 at 50 MHz),
; one timer tick per bit; every TxD/TxEN edge is written by the instruction
; right after a WAITD, so all edges sit on the tick grid. The longest path
; between two WAITDs is 9 slots (the bit loop; 10 slots a bit at 50 MHz).
;
; Limits. CLK_HZ must be a multiple of 2.5 MHz with at least 20 cycles a bit
; (asserted). Within a frame a POP blocks if the inbox is empty: the host
; must keep bytes coming (TASK.md: at least one every 64 cycles while there
; is room; a frame byte takes 10 bits = 200 cycles or more). The PUSH of L
; blocks while the outbox is full (16 unread bytes), delaying the next
; frame. L above 127 is not possible (7 bits). Nothing is validated: the
; reserved bit, the indicators and the header CRC are sent as given.
;
; Facts relied on (TASK.md / facts.md ids): K2.1 (NRZ, 1 = HIGH), K2.2 and
; K2.8 (TSS 3 to 5 bits), K2.3 (FSS), K2.4 (BSS), K2.5 (FES), K2.6 (TxEN
; HIGH at the end of the FES), K2.7 (TxEN LOW starts the transmission), K2.9
; (11 bits idle), K2.10 and K2.11 (2.5 Mbit/s), K2.13 to K2.15, K2.18,
; K2.19 (header layout), K2.20 and K2.21 (header CRC from the host), K2.22
; and K2.23 (frame CRC, channel A), K2.26 and K2.27 (TxEN active LOW, RxD).
;
; Registers: r0 byte being sent, r1 crc[23:8], r2 crc[7:0] in bits 15:8,
; r3 poly 0x5D6D (crc[23:8] save during the CRC bytes), r4 poly 0xCB00,
; r5 bit counter, r6 header byte 2, r7 payload byte counter / crc[7:0] save.

        .equ CLK_HZ, 60000000
        .equ BIT, CLK_HZ / 2500000          ; cycles a bit = timer period
        .assert CLK_HZ % 2500000 == 0, "CLK_HZ must be a multiple of 2.5 MHz"
        .assert BIT >= 20, "the bit loop needs 9 slots a bit (BIT >= 18), 20 kept"
        .equ TXD, 21                        ; uo5
        .equ TXEN, 22                       ; uo6, active LOW
        .equ TSS_BITS, 4                    ; 3 to 5 [K2.2, K2.8]
        .equ IDLE_BITS, 11                  ; then SETD 0 + WAITD 1: 12 or more [K2.9]
        .equ START_BITS, IDLE_BITS + (100 + BIT - 1) / BIT + 2   ; idle after reset

        set   TXEN                          ; transmitter off
        set   TXD
        ldw   r4, 0xCB00                    ; poly bits 7:0, in bits 15:8
        ldw   r0, BIT
        sett  r0                            ; one tick a bit
        waitd START_BITS                    ; idle bus before the first frame
frame:
        ldw   r3, 0x5D6D                    ; poly bits 23:8
        pop   r0                            ; header byte 0 (waits for the host)
        clr   TXD                           ; RxD still HIGH: TxEN is HIGH
        setd  0
        waitd 1
        clr   TXEN                          ; TSS starts
        ldw   r1, 0xFEDC                    ; CRC initial value, channel A [K2.22]
        ldw   r2, 0xBA00
        waitd TSS_BITS
        set   TXD                           ; FSS
        call  sendreg                       ; header byte 0
        call  sendpop                       ; header byte 1
        pop   r0                            ; header byte 2 (the host keeps the inbox fed)
        mov   r6, r0                        ; keep it: bits 7:1 = L
        call  sendreg                       ; header byte 2
        mov   r7, r6
        andi  r7, 0xFE                      ; 2L payload bytes
        call  sendpop                       ; header byte 3
        call  sendpop                       ; header byte 4
        mov   r7, r7
        beq   crc
pay:    call  sendpop                       ; payload byte
        djnz  r7, pay
crc:    mov   r3, r1                        ; save the CRC; the sends below trash r1, r2
        mov   r7, r2
        mov   r0, r1
        call  sendhi                        ; crc[23:16]
        mov   r0, r3
        call  sendreg                       ; crc[15:8]
        mov   r0, r7
        call  sendhi                        ; crc[7:0]
        waitd 1
        clr   TXD                           ; FES, LOW bit
        waitd 1
        set   TXD                           ; FES, HIGH bit
        waitd 1
        set   TXEN                          ; end of the FES: transmitter off [K2.6]
        shr   r6                            ; L
        push  r6
        waitd IDLE_BITS                     ; timing: only the PUSH may block (outbox full); a late end only lengthens the idle
        jmp   frame

; Send one byte with its BSS: sendpop takes it from the inbox, sendreg from
; r0 bits 7:0, sendhi from r0 bits 15:8. Enter before the WAITD that starts
; the BSS; returns right after the last bit is written. The byte is XORed
; into crc[23:16] and the CRC advanced 8 times (harmless for the CRC bytes,
; whose values were saved first).
sendpop:
        pop   r0                            ; header and payload bytes
sendreg:
        swap  r0
sendhi:
        waitd 1                             ; timing: a POP above may block only if the host stops feeding a frame
        set   TXD                           ; BSS, HIGH bit
        xor   r1, r0                        ; crc[23:16] ^= byte
        ldi   r5, 7
        waitd 1
        clr   TXD                           ; BSS, LOW bit
        shl   r2                            ; CRC step 1 of 8
        rcl   r1
        bcc   s1
        xor   r1, r3
        xor   r2, r4
s1:     shl   r0                            ; C = bit 7
bits:   waitd 1
        wrc   TXD                           ; bits 7 to 1
        shl   r2                            ; CRC steps 2 to 8
        rcl   r1
        bcc   s2
        xor   r1, r3
        xor   r2, r4
s2:     shl   r0                            ; C = next bit
        djnz  r5, bits
        waitd 1
        wrc   TXD                           ; bit 0
        ret
