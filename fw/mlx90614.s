; mlx90614.s: Keyer as an SMBus master writing MLX90614 temperature readings
; (task T2-59).
;
; What it does. For each reading the host gives (two inbox bytes, low then
; high), thread 0 sends one SMBus transaction to device 0x5A:
;     S B4 A 07 A Sr B4 A L A H A PEC A P
; PEC = CRC-8 (poly 0x07, init 0, MSB first, no final inversion) over
; B4 07 B4 L H (KT59.6), computed before the START. sigrok's i2c + mlx90614
; decoders show it as the temperature L | H << 8 times 0.02 K (KT59.9, KT59.10).
; Example: 0x3AD2 -> S B4 07 Sr B4 D2 3A 5B P, "301.16 K".
;
; Pins. SCL = uio4, SDA = uio5, both open-drain (OD) with external pull-ups
; (KT59.2): the firmware only pulls a line low (CLR) or releases it (SET), it
; never drives high (E1). Nothing is written before the first START (T9).
;
; Host interface. T0's inbox: readings as byte pairs, low byte then high byte,
; any 16-bit value; both are popped before the transaction starts. Readings go
; out in inbox order. The outbox is not used. Only thread 0 runs.
;
; Bus timing. One timer tick = TICK = ceil(CLK_HZ / 1 MHz) cycles (1 us at 60
; and 50 MHz). Per bit: SCL falls, SDA changes 3 ticks later, SCL rises 3
; ticks after that, and stays high 5 ticks: SCL period 11 us (about 91 kHz,
; KT59.1), low 6 us (>= 4.7, KT59.7), high 5 us (4 to 50), SDA set 3 us after
; the fall and 3 us before the rise (KT59.8). START to first SCL fall 5 us
; (tHD:STA >= 4.0); rise to repeated START 6 us (tSU:STA >= 4.7); rise to STOP
; 5 us (tSU:STO >= 4.0); STOP to next START >= 6 us (tBUF >= 4.7). Rise to
; rise: 11 us in bytes, 17 us across the repeated START (T1: 10 to 20 us).
; The ninth clock of every byte releases SDA (E2); the ACK bit is not read
; (E3), so a NACKed transaction runs the same way. No clock stretching is
; expected (KT59.12) and SCL is not read back.
;
; Limits. A transaction takes about 0.62 ms plus a few us of PEC work; the
; timing holds for CLK_HZ >= 10 MHz (the .assert); the timer constants are
; derived from CLK_HZ. Assemble with -D CLK_HZ=<n> for other clocks.
;
; TASK.md facts relied on: KT59.1, KT59.2, KT59.3, KT59.4, KT59.5, KT59.6,
; KT59.7, KT59.8, KT59.9, KT59.10, KT59.11, KT59.12.

.equ CLK_HZ, 60000000
.assert CLK_HZ >= 10000000, "the bit loop needs at least 10 MHz"
.equ TICK, (CLK_HZ + 999999) / 1000000   ; timer period: 1 us, rounded up

.equ SCL, 4                 ; uio4
.equ SDA, 5                 ; uio5

.equ T_LOW1, 3              ; SCL fall to SDA change (ticks)
.equ T_LOW2, 3              ; SDA change to SCL rise
.equ T_HIGH, 5              ; SCL rise to SCL fall; START to first SCL fall; rise to STOP
.equ T_SUSTA, 6             ; SCL rise to the repeated START's SDA fall
.equ T_BUF, 6               ; STOP to the end of the transaction (bus free)

; registers: r0 byte being sent ({byte, 0x80}: the ninth bit releases SDA)
;            r1 bit count, r2 timer period, r3 low byte << 8, r4 high byte << 8,
;            r5 CRC (in bits 15:8), r6 CRC polynomial 0x0700, r7 unused

reset:
        od      SCL                     ; open-drain, released (lines stay high)
        od      SDA
        ldw     r2, TICK
        ldw     r6, 0x0700

next:
        pop     r3                      ; reading, low byte
        swap    r3
        pop     r4                      ; reading, high byte
        swap    r4
        ldi     r5, 0                   ; PEC over B4 07 B4 L H
        ldw     r0, 0xB400
        call    crc8
        ldw     r0, 0x0700
        call    crc8
        ldw     r0, 0xB400
        call    crc8
        mov     r0, r3
        call    crc8
        mov     r0, r4
        call    crc8
        ori     r3, 0x80
        ori     r4, 0x80
        ori     r5, 0x80

        sett    r2                      ; tick grid starts here
        clr     SDA                     ; START (SCL high)
        ldw     r0, 0xB480              ; address 0x5A, write
        call    sbyte
        ldw     r0, 0x0780              ; command 0x07, RAM TOBJ1
        call    sbyte
                                        ; repeated START
        waitd   T_HIGH
        clr     SCL
        waitd   T_LOW1
        set     SDA                     ; (already released after the ACK clock)
        waitd   T_LOW2
        set     SCL
        waitd   T_SUSTA
        clr     SDA                     ; Sr
        ldw     r0, 0xB480              ; address 0x5A, write (KT59.10)
        call    sbyte
        mov     r0, r3                  ; low byte
        call    sbyte
        mov     r0, r4                  ; high byte
        call    sbyte
        mov     r0, r5                  ; PEC
        call    sbyte
                                        ; STOP
        waitd   T_HIGH
        clr     SCL
        waitd   T_LOW1
        clr     SDA
        waitd   T_LOW2
        set     SCL
        waitd   T_HIGH
        set     SDA                     ; P
        waitd   T_BUF                   ; bus free time before the next START
        jmp     next

; sbyte: send r0[15:7] (8 data bits MSB first, then a released ACK bit).
; Entry: SCL high, the deadline at the last SCL rise (or at the START).
sbyte:
        ldi     r1, 9
sb_bit:
        waitd   T_HIGH
        clr     SCL
        shl     r0                      ; C = next bit
        waitd   T_LOW1
        wrc     SDA
        waitd   T_LOW2
        set     SCL
        djnz    r1, sb_bit
        ret

; crc8: r5[15:8] = CRC-8/0x07 step over the byte in r0[15:8] (r0[7:0] = 0).
crc8:
        xor     r5, r0
        ldi     r1, 8
crc_bit:
        shl     r5
        bcc     crc_nx
        xor     r5, r6
crc_nx:
        djnz    r1, crc_bit
        ret
