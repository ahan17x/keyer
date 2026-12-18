; edid.s -- T2-42: Keyer as a display's DDC EEPROM (I2C slave 0x50, EDID 1.3).
;
; What it does. Thread 0 is the slave end of a DDC channel. It waits for a
; START (SDA falls while SCL is high), then counts SCL falling edges: it ACKs
; 0xA0 (0x50 write), the offset 0x00 and, after the repeated START, 0xA1
; (0x50 read), and then sends the 128-byte EDID 1.3 base block, bit 7 first,
; releasing SDA for the master's ACK after every byte. After byte 127 (the
; checksum, NACKed by the master) it leaves SDA released and waits for the
; next START. The address, R/W bit, offset and the master's ACKs are not
; checked: the master never varies (KT42.3). The block is the fixed table of
; TASK.md (KT42.8 to KT42.16) with bytes 8-17 and the name taken from the
; host message as the bytes go out, and the checksum (byte 127) computed
; as the bytes are sent: the low byte of minus the sum of bytes 0-126 (KT42.16).
;
; Pins. SCL = uio4: input only, never written (no clock stretching).
;       SDA = uio5: open drain (KT42.6): OD once, CLR pulls low, SET (or WRC
;       with C = 1) releases; never driven high. Other pins untouched.
;
; Timing (KT42.4, KT42.5). Every SDA write is made DLY + 2 slots after the
; slot that observes the SCL falling edge (WTF): 2*DLY + 7 or 8 cycles after
; the pad edge, i.e. 37-38 cycles at 60 MHz (window 18-207), 31-32 at 50 MHz
; (15-172), 11-12 at 10 MHz (3-34). SDA is never pulled low before the
; first SCL fall of a read (the first low is the ACK after the 8th fall).
; No WAITD is used, so there is no deadline to miss; the bit rate is set by
; the master's SCL (KT42.1, KT42.2, KT42.7: Standard-mode, 100 kHz).
;
; Host interface. Before each read the host writes one message to thread
; 0's inbox (KT42.9, KT42.10, KT42.15): 10 bytes = block bytes 8-17
; (manufacturer ID 2, product code 2, serial 4, week, year - 1990), then
; the monitor name (1-5 characters) and 0x0A. Bytes 8-17 are popped as they
; are sent; the name and its 0x0A are popped and sent from block byte 95,
; then 0x20 pads the field to byte 107 (13 bytes). Every message byte is
; taken during the read. Nothing is written to the outbox.
;
; Limits. The message must be in the inbox before the bytes that use it are
; sent (TASK: 100 us before START). A name field longer than 12 characters
; before the 0x0A is cut at 13 bytes (the rest stays in the inbox). The
; firmware relies on the master's fixed sequence (KT42.3): it counts SCL
; falls and does not resynchronise on a START inside a read. CLK_HZ from
; 8 MHz (the byte-to-byte code must fit in one SCL period) to 1 GHz (DELAY
; operand); TASK.md uses 60, 50 and 10 MHz.
;
; Facts relied on: KT42.1, KT42.2, KT42.3, KT42.4, KT42.5, KT42.6, KT42.7,
; KT42.8 to KT42.16 (block layout, message, name field, checksum). KT42.18
; (the decoder's reading of the timing bytes) is not used.
;
; Registers: r0 checksum sum (in the high byte), r1 byte to send (high
; byte), r2 r3 data words / counters, r4 shift register, r5 bit counter,
; r6 saved return address, r7 word counter.

        .equ CLK_HZ, 60000000
        .equ SCL, 4
        .equ SDA, 5
        .equ DLY, CLK_HZ / 4000000          ; DELAY slots after the SCL fall
        .assert CLK_HZ >= 8000000, "edid.s needs CLK_HZ >= 8 MHz"
        .assert DLY <= 255, "edid.s: DELAY operand out of range"
        ; earliest SDA change 2*DLY+7 cycles >= 300 ns; latest 2*DLY+8 <= 3.45 us
        .assert (2*DLY + 7) * 1000000000 >= 300 * CLK_HZ, "SDA change too early"
        .assert (2*DLY + 8) * 1000000000 <= 3450 * CLK_HZ, "SDA change too late"

        .org 0
reset:  od      SDA                 ; open drain, released
idle:   ldi     r0, 0
istart: wtf     SDA                 ; START: SDA falls ...
        bp0     SCL, istart         ; ... while SCL is high
        ; 0xA0: no change at F0..F7, ACK (low) after F8
        ldw     r4, 0xFF00
        ldi     r5, 9
        call    txbit
        ; offset 0x00: release after F9, ACK after F17
        ldw     r4, 0xFF00
        ldi     r5, 9
        call    txbit
        ; Sr and 0xA1: release after F18, (Sr fall F19), ACK after F27
        ldw     r4, 0xFF80
        ldi     r5, 10
        call    txbit
        ; ---- block bytes 0..126; byte 0 bit 7 goes out after F28
        ldi     r1, 0x00            ; 0
        call    txb
        ldw     r1, 0xFF00          ; 1-6
        ldi     r3, 6
        call    txrun
        ldi     r1, 0x00            ; 7
        call    txb
        ldi     r3, 10              ; 8-17: message bytes 0-9
        call    txpop
        ldw     r1, 0x0103          ; 18-23
        ldw     r2, 0x8022
        ldw     r3, 0x1378
        call    tx6
        ldw     r1, 0x0EEE          ; 24-29
        ldw     r2, 0x91A3
        ldw     r3, 0x544C
        call    tx6
        ldw     r1, 0x9926          ; 30-35
        ldw     r2, 0x0F50
        ldw     r3, 0x5421
        call    tx6
        ldw     r1, 0x0800          ; 36-37
        call    tx2
        ldw     r1, 0x0100          ; 38-53
        ldi     r3, 16
        call    txrun
        ldw     r1, 0x6419          ; 54-59
        ldw     r2, 0x0040
        ldw     r3, 0x4100
        call    tx6
        ldw     r1, 0x2630          ; 60-65
        ldw     r2, 0x1888
        ldw     r3, 0x3600
        call    tx6
        ldw     r1, 0x54BE          ; 66-71
        ldw     r2, 0x1000
        ldw     r3, 0x0018
        call    tx6
        ldw     r1, 0x0000          ; 72-77
        ldw     r2, 0x00FD
        ldw     r3, 0x0038
        call    tx6
        ldw     r1, 0x4B1E          ; 78-83
        ldw     r2, 0x3D08
        ldw     r3, 0x000A
        call    tx6
        ldw     r1, 0x2000          ; 84-89
        ldi     r3, 6
        call    txrun
        ldw     r1, 0x0000          ; 90-93
        ldw     r2, 0x00FC
        call    tx4
        ldi     r1, 0x00            ; 94
        call    txb
        ; 95-107: the name and its 0x0A from the message, then 0x20
        ldi     r3, 13
name:   pop     r1
        mov     r2, r1
        swap    r1
        call    txb
        dec     r3
        beq     named               ; 13 bytes sent
        cmpi    r2, 0x0A
        bne     name                ; bound 13
        ldw     r1, 0x2000
        call    txrun               ; r3 = 7..12 pad bytes
named:  ldw     r1, 0x0000          ; 108-113
        ldw     r2, 0x00FE
        ldw     r3, 0x004B
        call    tx6
        ldw     r1, 0x4559          ; 114-119
        ldw     r2, 0x4552
        ldw     r3, 0x0A20
        call    tx6
        ldw     r1, 0x2000          ; 120-125
        ldi     r3, 6
        call    txrun
        ldi     r1, 0x00            ; 126
        call    txb
        ; 127: checksum = -(sum of bytes 0..126), low 8 bits (in r0's high byte)
        neg     r0
        mov     r1, r0
        call    txb
        jmp     idle                ; SDA released; wait for the next START

; tx6 / tx4 / tx2: send r1, r2, r3 (as many words as named), high byte first.
tx6:    ldi     r7, 3
        bra     txn
tx4:    ldi     r7, 2
        bra     txn
tx2:    ldi     r7, 1
txn:    rdlr    r6
txnl:   call    txb
        swap    r1
        call    txb
        mov     r1, r2
        mov     r2, r3
        djnz    r7, txnl
        jmpr    r6

; txrun: send the high byte of r1, r3 times (r3 >= 1).
txrun:  rdlr    r6
txrl:   call    txb
        djnz    r3, txrl
        jmpr    r6

; txpop: pop r3 bytes from the inbox and send each (r3 >= 1).
txpop:  rdlr    r6
txpl:   pop     r1
        swap    r1
        call    txb
        djnz    r3, txpl
        jmpr    r6

; txb: send the high byte of r1 and add it to the sum in r0's high byte.
; Nine SCL falls: bits 7..0 after each of the first eight, release after
; the ninth (the master's ACK bit follows). Uses r4, r5; flags.
txb:    mov     r4, r1
        andi    r4, 0xFF
        xor     r4, r1              ; r4 = high byte << 8
        add     r0, r4
        ori     r4, 0x80            ; ninth bit: 1 (release)
        ldi     r5, 9
; txbit: r5 SCL falls; after each, SDA = next bit of r4 from bit 15.
txbit:  shl     r4                  ; C = next bit
        wtf     SCL
        delay   DLY
        wrc     SDA                 ; C = 1 releases, C = 0 pulls low
        djnz    r5, txbit
        ret
