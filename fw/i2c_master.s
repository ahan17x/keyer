; I2C controller (master) with clock stretching and a stretch timeout, one
; thread. Open-drain pins, external pull-ups. Standard-mode at 100 kHz and
; Fast-mode at 400 kHz, at the exact rate (below).
;
; Host protocol on the inbox, a small bytecode:
;   0x01            START (also serves as a repeated START)
;   0x02            STOP
;   0x03 n b0..bn-1 WRITE n bytes; pushes one status byte: 0 = all ACKed,
;                   k = byte k (1-based) was NACKed (remaining bytes are drained)
;   0x04 n          READ n bytes (ACK all but the last); pushes the n bytes
;   0x05            START the other thread (used by fw/capture_demo.s)
; Any other byte is ignored.
;
; Clock-stretch timeout: if a slave holds SCL low for longer than
; I2C_TMO_TICKS * I2C_TMO_PERIOD cycles (25 ms by default) the
; command is abandoned: both lines are released, the bytes of a WRITE still
; queued in the inbox are drained, and the status byte 0xFF is pushed. The
; host decides what to do next (typically STOP once the bus is free).
;
; Rate. CLK_HZ and I2C_HZ are set at load time (keyerasm -D, DECISIONS
; D-063); I2C_HZ is 100000 (Standard-mode, the default) or 400000
; (Fast-mode; docs/FACTS.md P5, C17). One SCL period is I2C_P cycles, the
; smallest even number of cycles that is not below CLK_HZ / I2C_HZ (a
; thread acts once every two cycles, so its edges are an even number of
; cycles apart): never above I2C_HZ, and as close to it as the chip allows.
;                        SCL period         SCL high      SCL low
;   400 kHz at 60 MHz    150 = 400.0 kHz    58 =  967 ns   92 = 1533 ns
;   400 kHz at 50 MHz    126 = 396.8 kHz    48 =  960 ns   78 = 1560 ns
;   100 kHz at 60 MHz    600 = 100.0 kHz   270 = 4500 ns  330 = 5500 ns
;   100 kHz at 50 MHz    500 = 100.0 kHz   226 = 4520 ns  274 = 5480 ns
; (cycles, measured on the golden model's pads.) Every clock of a transfer
; has this period, across its bytes too, while the host keeps the inbox
; ahead of the bus and takes the bytes read; when the thread has to wait for
; the host, SCL stays low for longer. On a real bus the period grows by the
; time SCL takes to rise: the high time is counted from the moment the
; thread sees SCL high (that is also what honours clock stretching).
;
; How: two timers' worth of SETT + WAITD 1 per bit. The low time's timer
; (r1, I2C_L) is started in the slot after SCL falls, and the instructions
; that fetch and put out the next bit run while it counts, so their number
; does not matter; the high time's timer (r5, I2C_H) is started once SCL is
; seen high. SCL low is I2C_L + 6 cycles and SCL high is I2C_H + 16 (the
; instructions between a timer's end and the edge, and the two synchroniser
; cycles of the wait for SCL), so I2C_L + I2C_H + 22 = I2C_P. The high time
; is 0.38 of the period in Fast-mode and 0.45 in Standard-mode. The same
; timers give the START and STOP times: SCL high before a repeated START
; and the bus free time after a STOP are at least I2C_L + 6, the START hold
; and the STOP set-up at least I2C_H + 6 cycles. SDA changes 10 cycles or
; more after SCL falls, and at least 6 + 2 * I2C_SUD cycles before it rises.
; The .asserts below refuse a build whose times would be under the mode's
; minimums (FACTS_PROTOCOLS KT15.18, KT15.20, KT21.7, KT27.20 to KT27.27).
;
; I2C_Q (the timing of this file before 2026-12-26, kept for the tools
; that step it: tools/bench_rates.py, the tests): -D I2C_Q=q replaces
; the above with the old shape, one bit = 3 * q + 34 cycles (q rounded down
; to even), SCL high q + 16 and low 2 * q + 18 cycles, whatever I2C_HZ is,
; and with no check against the bus minimums. Without -D, I2C_Q is still a
; third of a bit rounded up (167 at 50 MHz, 200 at 60 MHz for 100 kHz) and
; nothing else uses it.
;
; Registers: r0 data and shift register, r1 I2C_L, r2 bit counter, r3 byte
; count, r4 status (non-zero only inside a WRITE, see i2c_timeout),
; r5 I2C_H, r7 timeout timer period. r6 is free.

.equ CLK_HZ, 60000000   ; default the hardened clock (D-066); keyerasm -D sets another (D-063)
.equ I2C_HZ, 100000
.equ I2C_QD, (CLK_HZ + 3 * I2C_HZ - 1) / (3 * I2C_HZ)
.equ I2C_Q, I2C_QD
.equ I2C_OLD, I2C_Q != I2C_QD                   ; 1: I2C_Q was set with -D, the old shape
.equ I2C_FAST, I2C_HZ > 100000                  ; 1: Fast-mode minimums, 0: Standard-mode
.equ I2C_P, 2 * ((CLK_HZ + 2 * I2C_HZ - 1) / (2 * I2C_HZ))
.equ I2C_WH, 2 * ((I2C_P * (45 - 7 * I2C_FAST) + 100) / 200)    ; SCL high, cycles
.equ I2C_H, I2C_OLD * I2C_Q + (1 - I2C_OLD) * (I2C_WH - 16)
.equ I2C_L, I2C_OLD * (4 * (I2C_Q / 2) + 12) + (1 - I2C_OLD) * (I2C_P - I2C_WH - 6)
.equ I2C_TLOW, 4700 - 3400 * I2C_FAST           ; ns: tLOW, tSU;STA, tBUF
.equ I2C_THIGH, 4000 - 3400 * I2C_FAST          ; ns: tHIGH, tHD;STA, tSU;STO
.equ I2C_TSU, 250 - 150 * I2C_FAST              ; ns: tSU;DAT
.equ I2C_SUC, (I2C_TSU * (CLK_HZ / 1000) + 999999) / 1000000 + 1   ; tSU;DAT in cycles, one to spare
.equ I2C_SUD, (1 - I2C_OLD) * (I2C_SUC > 6) * ((I2C_SUC - 5) / 2)
.equ I2C_TMO_PERIOD, CLK_HZ / 1000      ; cycles per timeout tick: 1 ms
.equ I2C_TMO_TICKS, 25          ; 25 ticks of 1 ms = 25 ms
.assert I2C_TMO_PERIOD <= 65535, "i2c_master.s: I2C_TMO_PERIOD above 65535 (clock above 65 MHz)"
.assert (I2C_H >= 1) & (I2C_H <= 65535) & (I2C_L >= 2) & (I2C_L <= 65535), "i2c_master.s: a bit time out of the timer's range"
.assert I2C_OLD | (I2C_HZ <= 400000), "i2c_master.s: I2C_HZ above 400 kHz (Fast-mode) is not supported"
.assert I2C_OLD | ((I2C_H + 5) * 1000000 >= I2C_THIGH * (CLK_HZ / 1000)), "i2c_master.s: CLK_HZ too low for I2C_HZ (SCL high, START hold)"
.assert I2C_OLD | ((I2C_L + 5) * 1000000 >= I2C_TLOW * (CLK_HZ / 1000)), "i2c_master.s: CLK_HZ too low for I2C_HZ (SCL low, bus free)"
.assert I2C_OLD | (I2C_L >= 2 * (14 + I2C_SUD)), "i2c_master.s: CLK_HZ too low for I2C_HZ (the low time is shorter than the code in it)"
.equ SCL, uio2
.equ SDA, uio3

i2c_init:
        od    SCL               ; open-drain, released
        od    SDA
        ldw   r1, I2C_L
        ldw   r5, I2C_H
        ldw   r7, I2C_TMO_PERIOD
i2c_cmd:
        ldi   r4, 0             ; not inside a WRITE
        pop   r0
        cmpi  r0, 1
        beq   i2c_start
        cmpi  r0, 2
        beq   i2c_stop
        cmpi  r0, 3
        beq   i2c_write
        cmpi  r0, 4
        beq   i2c_read
        cmpi  r0, 5
        bne   i2c_cmd
        start                   ; 0x05: wake the other thread (capture demo)
        bra   i2c_cmd

i2c_start:                      ; valid from idle and as a repeated START
        set   SDA
        sett  r1
        waitd 1                 ; SCL low (a repeated START), SDA set up
        set   SCL
        sett  r7                ; stretch timeout: coarse timer, I2C_TMO_TICKS ticks
        setd  I2C_TMO_TICKS
        wt1t  SCL               ; honour stretching, give up at the deadline
        bcs   i2c_timeout
        sett  r1
        waitd 1                 ; SCL high before the START (tSU;STA, bus free)
        clr   SDA               ; SDA falls while SCL is high
        sett  r5
        waitd 1                 ; tHD;STA
        clr   SCL
        sett  r1                ; the low time starts
        bra   i2c_cmd

i2c_stop:
        clr   SDA
        sett  r1
        waitd 1                 ; SCL low, SDA set up
        set   SCL
        sett  r7
        setd  I2C_TMO_TICKS
        wt1t  SCL
        bcs   i2c_timeout
        sett  r5
        waitd 1                 ; tSU;STO
        set   SDA               ; SDA rises while SCL is high
        sett  r1
        waitd 1                 ; bus free (tBUF)
        bra   i2c_cmd

i2c_write:
        pop   r3                ; n
        sett  r1                ; the host may have been slow: a whole low time before the first bit
        cmpi  r3, 0
        beq   i2c_wdone
i2c_wloop:
        inc   r4                ; r4 = index of the byte in flight (1-based)
        popnb r0                ; C = 1: the host had the byte ready, the bit grid goes on
        bcs   i2c_wbyte
        pop   r0                ; it had not: wait for it, then a whole low time
        sett  r1
i2c_wbyte:
        swap  r0                ; MSB first via RCL
        ldi   r2, 8
i2c_wbit:
        rcl   r0
        call  i2c_bit
        djnz  r2, i2c_wbit
        setc                    ; release SDA for the acknowledge
        call  i2c_bit           ; C = ACK bit (1 = NACK)
        bcs   i2c_wnack
        dec   r3
        bne   i2c_wloop
i2c_wdone:
        ldi   r4, 0
        push  r4                ; status 0: everything ACKed
        bra   i2c_cmd
i2c_wnack:
        dec   r3                ; drain what the host already queued
        beq   i2c_wdrained
        pop   r0
        bra   i2c_wnack

i2c_timeout:                    ; SCL held low past the deadline: abandon the command
        set   SDA               ; release both lines
        set   SCL
        cmpi  r4, 0
        ldi   r4, 0xFF          ; status 0xFF: bus timeout (LDI leaves the flags)
        bne   i2c_wnack         ; inside a WRITE: r3 - 1 bytes still to come, drain them
i2c_wdrained:
        push  r4                ; k = the NACKed byte, or 0xFF
        bra   i2c_cmd

i2c_read:
        pop   r3                ; n
        sett  r1                ; a whole low time before the first bit
        cmpi  r3, 0
        beq   i2c_cmd
i2c_rloop:
        ldi   r2, 8
i2c_rbit:
        setc                    ; SDA released: the slave drives it
        call  i2c_bit           ; C = the bit
        rcl   r0
        djnz  r2, i2c_rbit
        pushnb r0               ; C = 1: the host took the byte, the bit grid goes on
        bcs   i2c_rack
        push  r0                ; outbox full: wait for the host, then a whole low time
        sett  r1
i2c_rack:
        cmpi  r3, 2             ; C = 1 on the last byte: NACK it, ACK the others
        call  i2c_bit
        dec   r3
        bne   i2c_rloop
        bra   i2c_cmd

; ---- bit level: C -> SDA (1 = released), one clock pulse, C = SDA sampled
;      while SCL is high. SCL is low on entry and exit, and the low time's
;      timer has been running since SCL fell. A leaf routine; a timeout jumps
;      straight to i2c_timeout, abandoning the call.
i2c_bit:
        wrc   SDA               ; 1 = release, 0 = drive low
        delay I2C_SUD           ; SDA set up, also when the low time is already over
        waitd 1                 ; the rest of the low time
        set   SCL
        sett  r7
        setd  I2C_TMO_TICKS
        wt1t  SCL               ; clock stretching, with timeout
        bcs   i2c_timeout
        sett  r5
        waitd 1                 ; high
        rdc   SDA
        clr   SCL
        sett  r1                ; the low time starts
        ret
