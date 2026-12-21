; lm75.s: thread 0 is an LM75 temperature sensor, I2C slave at address 0x48.
;
; What it does
;   Answers an I2C master's reads of the LM75 temperature register (pointer 0
;   from power-up, so no pointer write, KT21.6). For each read of 0x48
;   (address byte 0x91) it ACKs, then sends the next two bytes from the
;   inbox, MSB first: D15..D8, then D7..D0 (KT21.4, KT21.5), unchanged.
;   Reads of any other address (0x49, 0x4C, ...) are not ACKed, SDA is not
;   touched and no reading is taken from the inbox. The LM75 makes no clock
;   and does not stretch SCL (KT21.1), so SCL is only ever read.
;
; Pins (KT21.10)
;   uio4 = SCL, input only (never driven).
;   uio5 = SDA, open-drain (`od`): pulled low or released, never driven high.
;
; Host interface
;   Inbox of thread 0: readings of two bytes, D15..D8 then D7..D0, one
;   reading per read of 0x48, in order. A reading is popped right after the
;   address ACK, before its first bit goes out. Outbox: not used.
;   Thread 1: not used.
;
; Protocol handled (TASK.md, "What the master does")
;   START, address byte, ninth clock; for 0x91: data byte, master ACK, data
;   byte, master NACK; STOP. No writes, no repeated STARTs (KT21.11). START
;   is SDA falling while SCL is high after the bus was free (both lines
;   high); STOP is SDA rising while SCL is high (KT21.10). Address 0x48 is
;   1001 A2 A1 A0 with A2 = A1 = A0 = 0 (KT21.3).
;
; Timing (KT21.2, KT21.7, KT21.8, KT21.9)
;   Pure edge-following: no timer, no WAITD. Every SDA change (ACK pull,
;   data bit, release) is made by the instruction after (or two after) a
;   `wt0 SCL` that saw the SCL fall, so it lands while SCL is low, after the
;   fall, and RESP_MAX cycles or less after it: about 6 to 10 cycles, well
;   inside tVD;DAT / tVD;ACK = 0.9 us at 400 kHz (45 cycles at 50 MHz).
;   The work done while SCL is in one phase is at most ~10 slots (20
;   cycles), well inside the shortest phase (SCL high 1.0 us at 400 kHz).
;
; Limits
;   Bus rates up to 400 kHz (KT21.2) at CLK_HZ >= 25 MHz (the .assert below
;   checks the 0.9 us response bound; the phase-length margin holds there
;   too). Writes, pointer writes, repeated STARTs and clock stretching are not
;   supported (they do not occur, KT21.6, KT21.11). A read of 0x48 with an
;   empty inbox blocks after the ACK (the host queues all readings first).
;
; Facts relied on: KT21.1, KT21.2, KT21.3, KT21.4, KT21.5, KT21.6, KT21.7,
; KT21.8, KT21.9, KT21.10, KT21.11.

        .equ CLK_HZ, 60000000
        .equ SCL, uio4
        .equ SDA, uio5
        .equ ADDR_RD, 0x91              ; 0x48 << 1 | R/W = 1 (KT21.3)
        .equ RESP_MAX, 12               ; worst SCL fall to SDA change, cycles (measured <= 10)
        .equ TVD_NS, 900                ; tVD;DAT at 400 kHz (KT21.8)
        .assert RESP_MAX * 1000000000 <= TVD_NS * CLK_HZ, "CLK_HZ too low for tVD;DAT at 400 kHz"
        .assert CLK_HZ >= 25000000, "CLK_HZ below the tested range"

reset:
        od      SDA                     ; open-drain, released (KT21.10)

; Bus free: wait for SCL high and SDA high (power-up or the STOP after a
; transaction), then a START: SDA falling while SCL stays high.
idle:
        wt1     SCL
        wt1     SDA                     ; STOP (or idle bus at power-up)
        wt0     SDA                     ; START
        bp0     SCL, idle               ; SDA fell with SCL low: not a START
        ldi     r0, 0
        ldi     r3, 8
abit:                                   ; address byte, MSB first, read on SCL rise
        wt0     SCL
        wt1     SCL
        rdc     SDA
        rcl     r0
        djnz    r3, abit
        cmpi    r0, ADDR_RD             ; Z = 1: a read of us
        wt0     SCL                     ; 8th fall of the address byte
        bne     ninth                   ; not us: leave SDA alone, take nothing
        clr     SDA                     ; ACK (tVD;ACK)
        pop     r1                      ; D15..D8
        pop     r2                      ; D7..D0
        swap    r1                      ; byte to bits 15:8, shifted out with SHL
        swap    r2
        wt1     SCL                     ; 9th rise: the master reads the ACK
        call    sendbyte                ; first data byte; returns after its 8th fall
        wt1     SCL                     ; 9th rise: master ACK
        mov     r1, r2
        call    sendbyte                ; second data byte
ninth:                                  ; ninth clock (NACK), then the STOP
        wt1     SCL
        wt0     SCL
        jmp     idle

; Send r1[15:8] MSB first. Entered while SCL is high in the clock before the
; byte; each bit goes on SDA right after the SCL fall that opens its clock
; (the first after the 9th fall keeps or releases the ACK). Returns after
; the byte's 8th fall with SDA released for the master's ACK or NACK.
sendbyte:
        ldi     r3, 8
sbit:
        shl     r1                      ; C = next bit (pin waits leave C alone)
        wt0     SCL                     ; the fall that opens this bit's clock
        wrc     SDA                     ; 1 releases, 0 pulls low
        wt1     SCL                     ; the master reads it on the rise
        djnz    r3, sbit
        wt0     SCL                     ; 8th fall
        set     SDA                     ; release
        ret
