; avr_isp.s: Keyer as the target AVR of In-System Programming (T2-29).
;
; What it does. While RESET is low the firmware is an SPI mode 0 slave, MSB
; first, 8-bit (KT29.1, KT29.12, KT29.13): it samples MOSI at each SCK rise
; and writes the next MISO bit after each SCK fall (KT29.4). Every byte it
; returns is the byte it received in the byte before (KT29.10), counted in
; 4-byte instructions (KT29.5); in byte 4 of a read (first byte $20 $28 $30
; $50 $58 or $A0) it returns the next byte of its inbox instead. Each RESET
; fall starts a session at a byte boundary: the bit and byte counts restart
; and the first byte returns 0 (KT29.11, KT29.12); at power-up RESET and SCK
; are low and the first session starts at reset (KT29.2). While RESET is
; high SCK and MOSI are ignored and MISO is left alone. The signature,
; fuse, lock and memory answers all come from the host (KT29.6, KT29.7,
; KT29.14, KT29.17); the Programming Enable and Chip Erase echoes come from
; the shift-register rule (KT29.11, KT29.18).
;
; Pins. ui3 (pin 11) SCK in, ui4 (pin 12) MOSI in, ui5 (pin 13) RESET in
; (active low), uo5 (pin 21) MISO out.
;
; Host interface. Thread 0 only. Inbox: the answer of every read, one byte
; each, in the order the reads come (signature bytes included). Outbox and
; thread 1 unused.
;
; Limits. No timer and no WAITD: every action follows an SCK or RESET
; level. After an SCK fall the new MISO bit is on the pad within
; MISO_WORST cycles (at most 22: 2 synchroniser, 2 wait re-evaluation, 9
; slots), so at any CLK_HZ >= 22 MHz it lands within 1 us of the fall (the
; judge's limit; a real ATtiny85 takes 100 ns, KT29.9). After a byte's last
; SCK fall the firmware needs IDLE_WORST cycles (about 70) before the next
; SCK rise, far less than one 4 us SCK phase (KT29.8). The inbox byte of a
; read is popped (blocking) at byte 3's last fall: TASK.md says it is there
; long before. Instructions other than the six read opcodes are echoed.
;
; Facts relied on: KT29.1, KT29.2, KT29.4, KT29.5, KT29.6, KT29.7, KT29.8,
; KT29.9, KT29.10, KT29.11, KT29.12, KT29.13, KT29.14, KT29.17, KT29.18.

        .equ CLK_HZ, 60000000

        .equ SCK,  11           ; ui3
        .equ MOSI, 12           ; ui4
        .equ RST,  13           ; ui5, active low
        .equ MISO, 21           ; uo5

        .equ MISO_WORST, 22     ; cycles from an SCK fall on the pad to MISO on the pad
        .equ IDLE_WORST, 70     ; cycles from a byte's last fall to the rise poll
        .assert MISO_WORST * 1000000 <= CLK_HZ, "MISO must follow the SCK fall within 1 us"
        .assert IDLE_WORST * 1000000 <= 4 * CLK_HZ, "byte bookkeeping must fit one 4 us SCK phase"

; Registers
;   r0  bits still to send, next one in bit 15
;   r1  byte being received (MOSI shifted in at bit 0)
;   r2  bits left in this byte
;   r3  index of the byte in its instruction, 0..3
;   r5  1 when the byte being received is byte 3 of a read (pop at its last fall)
;   r7  1 when the current instruction is a read

        BRA   session           ; power-up: RESET is already low (KT29.2)
sess_end:
        WT0   RST               ; ignore SCK and MOSI until RESET falls
session:                        ; RESET is low; a byte boundary
        LDI   r3, 0
        LDI   r5, 0
        LDI   r7, 0
        LDI   r0, 0             ; the first byte of a session is free: send 0
        CLR   MISO              ; before the session's first SCK rise
byte:
        LDI   r2, 8
        LDI   r1, 0
rise:
        BP1   RST, sess_end     ; RESET high: session over, SCK is no data
        BP0   SCK, rise
        RDC   MOSI              ; take MOSI at the rise
        RCL   r1
        WT0   SCK               ; the fall
        DEC   r2
        BEQ   last
        SHL   r0                ; bits 6..0 of this byte
        WRC   MISO
        BRA   rise
last:
        ; last fall of the byte: send the MSB of the next byte
        MOV   r0, r1            ; echo the byte just received
        CMPI  r5, 0
        BEQ   load
        POP   r0                ; byte 4 of a read: the host's answer
load:
        SWAP  r0
        SHL   r0
        WRC   MISO
        ; bookkeeping, before the next rise (at least one SCK phase away)
        CMPI  r3, 0
        BNE   count
        LDI   r7, 1             ; byte 1 done: is it a read?
        CMPI  r1, 0x20
        BEQ   count
        CMPI  r1, 0x28
        BEQ   count
        CMPI  r1, 0x30
        BEQ   count
        CMPI  r1, 0x50
        BEQ   count
        CMPI  r1, 0x58
        BEQ   count
        CMPI  r1, 0xA0
        BEQ   count
        LDI   r7, 0
count:
        INC   r3
        ANDI  r3, 3
        LDI   r5, 0
        CMPI  r3, 2             ; the next byte is byte 3: its last fall sends the answer
        BNE   byte
        MOV   r5, r7
        BRA   byte
