; t55xx.s: T5557/ATA5577C reader-to-tag downlink (Keyer is the reader).
;
; What it does
;   Drives a 125 kHz field on uo5 (a square wave, half period CLK_HZ/250000
;   cycles) and sends each host command to the tag by pulse-interval coded
;   gaps (field off = line held low):
;     field on 1521 half periods (760.5 FC) from the first edge of the run,
;       or from the end of the previous command's last write gap,
;     start gap 30 half periods (15 FC),
;     per bit: field on 39 half periods (19.5 FC) for a 0, 103 (51.5 FC)
;       for a 1, then a write gap of 20 half periods (10 FC).
;   The field stays on (toggling) at all other times. Every edge is written
;   by the instruction right after a WAITD on one timer whose period is one
;   half period, so all edges sit on the tick grid, exact to the cycle.
;
; Pins
;   uo5 (pin 21): antenna drive. No other pin is used.
;
; Host interface (thread 0)
;   Inbox, per command: N (1..70), then ceil(N/8) bytes, first bit in bit 7
;   of the first byte; unused low bits of the last byte are ignored.
;   Outbox: N, pushed (non-blocking) right after the command's last write gap.
;   If no command is waiting when the 1521-half-period hold is due to end,
;   the field stays on and the start gap follows as soon as N arrives.
;
; Limits
;   N = 0 is not supported (N must be 1..70). The data bytes of a command
;   must reach the inbox before they are needed (each one is popped during
;   the write gap before its first bit); a late byte lengthens that gap.
;   The outbox push is dropped if the outbox is full (16 unread results).
;   CLK_HZ must give a half period of at least 16 cycles (CLK_HZ >= 4 MHz),
;   within 1 % of 4 us.
;
; TASK.md facts relied on: K10.1 (fC 125 kHz, FC = 8 us), K10.2 (on-off
;   keying), K10.3/K10.6 (0 and 1 field-on windows), K10.4 (start gap),
;   K10.5 (write gap), K10.7 (more than 64 FC without a gap ends the
;   command), K10.8 (field on about 3 ms before the start gap), K10.9 (field
;   kept on afterwards for programming), K10.10/K10.11 (opcode and lengths:
;   the firmware sends any N bits as given), K10.12 (bits in order).

        .equ CLK_HZ, 60000000
        .equ HALF, (CLK_HZ + 125000) / 250000      ; cycles per half period (4 us)
        .assert HALF >= 16, "half period too short for the toggle loop"
        .assert (HALF * 250000 - CLK_HZ) * 100 <= CLK_HZ, "half period more than 1 % long"
        .assert (CLK_HZ - HALF * 250000) * 100 <= CLK_HZ, "half period more than 1 % short"

        .equ ANT, uo5
        .equ HOLD, 1521         ; field on before a start gap, half periods (760.5 FC)
        .equ SGAP, 30           ; start gap, half periods (15 FC)
        .equ WGAP, 20           ; write gap, half periods (10 FC)
        .equ ON0, 39            ; field-on time of a 0, half periods (19.5 FC)
        .equ ON1, 103           ; field-on time of a 1, half periods (51.5 FC)

; Registers
;   r1 next level to write on uo5     r2 toggle count for tog
;   r3 bits left in the command       r4 current data byte (in bits 15:8)
;   r5 bits left in r4                r6 N (for the outbox)
;   r7 scratch

        .org 0
start:
        LDW   r7, HALF
        SETT  r7                ; one tick per half period
        LDI   r1, 1
        OUTR  ANT, r1           ; field on: first edge of the run (rising)
        LDI   r1, 0             ; next edge is falling

cmd:                            ; line high, just after a rising edge
        LDW   r2, HOLD - 1
        CALL  tog               ; 1520 half periods: ends high, r1 = 0
idle:
        BFNE  go                ; next command waiting: start it
        LDI   r2, 2
        CALL  tog               ; keep the field on, one full period
        BRA   idle
go:
        LDI   r2, 1
        CALL  tog               ; falling edge: the start gap begins, r1 = 1
        POP   r3                ; N
        MOV   r6, r3
        LDI   r5, 0             ; no data byte loaded
        CALL  nextbit           ; r2 = field-on time of the first bit
        WAITD SGAP              ; timing: POP of N and the first data byte (already in the inbox)
        OUTR  ANT, r1           ; rising edge: end of the start gap
        XORI  r1, 1
bitlp:
        CALL  tog               ; field on for the bit, ends with a falling edge
        DEC   r3
        BEQ   last
        CALL  nextbit
        WAITD WGAP              ; timing: POP of the next data byte (already in the inbox)
        OUTR  ANT, r1           ; rising edge: end of the write gap
        XORI  r1, 1
        BRA   bitlp
last:
        WAITD WGAP
        OUTR  ANT, r1           ; rising edge: end of the last write gap
        XORI  r1, 1
        PUSHNB r6               ; report N
        JMP   cmd

; tog: r2 edges, one per tick, starting at the next tick. r1 = next level.
tog:
        WAITD 1
        OUTR  ANT, r1
        XORI  r1, 1
        DJNZ  r2, tog
        RET

; nextbit: r2 = ON0 or ON1 for the next bit of the command; pops a new
; data byte when the current one is used up.
nextbit:
        CMPI  r5, 0
        BNE   nb_have
        POP   r4
        SWAP  r4                ; first bit in bit 15
        LDI   r5, 8
nb_have:
        DEC   r5
        LDI   r2, ON0
        SHL   r4                ; C = bit
        BCC   nb_done
        LDI   r2, ON1
nb_done:
        RET
