; jtag_ejtag.s: Keyer as a MIPS EJTAG debug probe (JTAG master), thread 0.
;
; What it does. Takes scan commands from thread 0's inbox, clocks them out
; on TCK/TMS/TDI at 250 kHz and answers each IR or DR scan with the TDO
; bits it read:
;   0x40        TAP reset: TMS 1,1,1,1,1,0 (6 TCK), ends in Run-Test/Idle.
;               No reply.
;   0x00-0x1F   IR scan of 5 bits with this value: TMS 1,1,0,0, then 5
;               bits with TMS 0,0,0,0,1, then 1,0 (11 TCK). Reply: 1 byte,
;               the first TDO bit read in bit 0, bits 7:5 = 0.
;   0x80-0xBF   DR scan of n = (byte & 0x3F) + 1 bits, followed by
;               ceil(n/8) TDI bytes (bit 0 of the first byte shifted
;               first): TMS 1,0,0, n bits (TMS 1 on the last), then 1,0
;               (n + 5 TCK). Reply: ceil(n/8) bytes of TDO, first bit read
;               in bit 0 of the first byte, unused high bits 0.
;   Every scan starts and ends in Run-Test/Idle; Pause is never entered;
;   Test-Logic-Reset only in 0x40.
;
; Pins (push-pull outputs): TCK = uo5 (pin 21), TMS = uo6 (pin 22),
; TDI = uo7 (pin 23). TDO = ui3 (pin 11, input).
;
; Host interface: thread 0 inbox = commands and data bytes; thread 0
; outbox = reply bytes. Thread 1 is not used.
;
; Wire timing (TASK.md "Rate and wire rules"). Q = 1 us in cycles
; (CLK_HZ / 1000000, rounded up), one timer tick; a TCK cycle is 4 ticks
; (T = 4 us, 250 kHz) plus 2 slots. Each TCK cycle (routine `cyc`) ends the
; previous high phase on the tick grid, drives TCK low, restarts the timer
; (SETT), writes TMS and TDI (2 to 6 cycles after the fall, while TCK is
; low, 2Q - 6 cycles before the rise), reads TDO one tick after the restart
; (at least 1 us after the fall, before the rise) and raises TCK two ticks
; after the restart. Low and high phases are 2 us nominal; the caller's
; work for the next bit is done in the high phase. A POP or PUSH that
; waits (inbox empty, outbox full) only lengthens a phase: the high phase
; if inside a scan, the low phase between commands; the timer is restarted
; after every fall, so no later phase is shortened.
;
; Limits: CLK_HZ from 30 MHz up (the high-phase work must fit in one tick;
; .assert below). Thread 0 only. TCK rests low between commands.
;
; TASK.md facts relied on: KT26.2 (TMS/TDI sampled on rising TCK, TDO
; changes on falling), KT26.3 (16-state TAP), KT26.4 (5 x TMS=1 resets),
; KT26.5 (5-bit IR), KT26.12 (LSB first), KT26.13/KT26.14 (slow TCK is
; allowed), KT26.20 (no Pause states), KT26.1 (no TRST).

        .equ CLK_HZ, 60000000
        .equ Q, (CLK_HZ + 999999) / 1000000   ; cycles per tick (1 us)
        .assert CLK_HZ >= 30000000, "high-phase work needs Q >= 30 cycles"
        .assert Q <= 65535, "timer period is 16 bits"

        .equ TCK, uo5
        .equ TMS, uo6
        .equ TDI, uo7
        .equ TDO, ui3

; registers
;   r0  TDI byte (bit 0 is the next TDI bit)
;   r1  TDO accumulator (RCR into bit 15)
;   r2  bits left in the current byte
;   r3  loop counter
;   r4  TMS for the next TCK cycle (bit 0)
;   r5  Q (timer period), constant
;   r6  command / bits left in the scan

start:  ldw   r5, Q
main:   pop   r6                ; next command (TCK is low here)
        ldi   r0, 0
        ldi   r4, 1
        cmpi  r6, 0x40
        beq   treset
        cmpi  r6, 0x80
        bcc   dr                ; 0x80-0xBF

; ---- IR scan: TMS 1,1,0,0, 5 bits (0,0,0,0,1), 1,0
        call  cyc0              ; TMS 1: Select-DR-Scan
        call  cyc               ; TMS 1: Select-IR-Scan
        ldi   r4, 0
        call  cyc               ; TMS 0: Capture-IR
        call  cyc               ; TMS 0: Shift-IR
        mov   r0, r6            ; TDI bits = the instruction
        ldi   r6, 5
        bra   shift

; ---- DR scan: TMS 1,0,0, n bits, 1,0
dr:     andi  r6, 0x3F
        inc   r6                ; n = 1..64
        call  cyc0              ; TMS 1: Select-DR-Scan
        ldi   r4, 0
        call  cyc               ; TMS 0: Capture-DR
        pop   r0                ; first TDI byte
        call  cyc               ; TMS 0: Shift-DR

; ---- shift r6 bits (r4 = 0, r0 = first TDI byte), TMS 1 on the last
shift:  ldi   r1, 0
        ldi   r2, 8
sloop:  cmpi  r6, 1
        bne   s1
        ldi   r4, 1             ; last bit: TMS 1 (Exit1)
s1:     call  cyc
        shr   r0
        dec   r6
        beq   sdone
        djnz  r2, sloop
        swap  r1                ; a whole TDO byte, more bits to come
        push  r1
        ldi   r1, 0
        pop   r0                ; next TDI byte
        ldi   r2, 8
        bra   sloop
sdone:  dec   r2                ; r2 - 1 = unused high bits of the last byte
        beq   spush
spad:   shr   r1
        djnz  r2, spad          ; bound 7
spush:  swap  r1
        push  r1
        ldi   r0, 0
        ldi   r4, 1
        call  cyc               ; TMS 1: Update
        ldi   r4, 0
        call  cyc               ; TMS 0: Run-Test/Idle
        call  fall
        jmp   main

; ---- TAP reset: TMS 1 x 5, then 0
treset: call  cyc0
        ldi   r3, 4
trl:    call  cyc
        djnz  r3, trl
        ldi   r4, 0
        call  cyc               ; TMS 0: Run-Test/Idle
        call  fall
        jmp   main

; ---- one TCK cycle. cyc: from TCK high (just after a rise); cyc0: from
; TCK low (start of a command). TMS = r4[0], TDI = r0[0]; the TDO read in
; the low phase is rotated into r1 bit 15. Returns just after the rise.
cyc:    waitd 2                 ; timing: a POP of the next TDI byte or a PUSH of a TDO byte may wait in the high phase; that only lengthens it, and SETT restarts the grid after the fall
        clr   TCK
cyc0:   sett  r5
        outr  TMS, r4
        outr  TDI, r0
        waitd 1
        rdc   TDO
        waitd 1
        set   TCK
        rcr   r1
        ret

; ---- end the high phase of the last TCK cycle of a command
fall:   waitd 2
        clr   TCK
        ret
