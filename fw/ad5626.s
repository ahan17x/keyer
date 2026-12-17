; ad5626.s: Keyer as the SPI master writing 12-bit codes to an Analog Devices
; AD5626 nanoDAC (task T2-22).
;
; What it does. Thread 0 takes two inbox bytes per value and sends one
; 12-bit frame per value, in the order received, in SPI mode 3 (CPOL = 1,
; CPHA = 1: SCLK idles high, SDIN changes after each falling SCLK edge and
; is clocked in on the rise), most significant bit first, exactly 12 clocks
; per CS-low window. After each frame it gives LDAC one low pulse, which
; copies the shift register into the DAC register.
;
; Pins (bench set):
;   SCLK = uo5 (pin 21)   idles high; raised once at start-up
;   SDIN = uo6 (pin 22)   data, MSB first
;   CS   = uio4 (pin 4)   active low; push-pull, SET before OEN so it never
;                         goes low at start-up (the pull-up holds it high
;                         from reset)
;   LDAC = uio5 (pin 5)   active low; same start-up rule as CS
;   CLR of the DAC is not driven (tied high on the board, KT22.10).
;
; Host interface. Thread 0 inbox, two bytes per value: byte 0 = code bits
; 11..8 in bits 3..0 (bits 7..4 are masked off), byte 1 = code bits 7..0.
; The outbox is not used. Only thread 0 runs.
;
; Timing. H = CLK_HZ / (2 * SCLK_HZ) cycles is half an SCLK period and the
; thread's timer period; every edge is the instruction after a WAITD 1, so
; edges sit on the tick grid, each phase H cycles (H - 1 to H + 1 when H is
; odd: the wait completes in the thread's next slot after the tick).
; Per frame, in ticks after CS falls: SCLK falls at 1, rises at 2, ... the
; 12th rise at 24, CS rises at 25, LDAC falls at 26, rises at 27, and the
; next CS fall is at least one more tick later (28 ticks, 14 SCLK periods,
; plus the time to take the next value from the inbox).
; SDIN is written two slots (4 cycles) after the SCLK fall, at least
; H - 6 cycles before the next rise, and never while SCLK is high with CS
; low.
;
; Limits. H must be at least 10 cycles (each phase has at most 4 slots of
; work; the .assert below), so SCLK_HZ <= CLK_HZ / 20 (3 MHz at 60 MHz), and
; at most 65535. No upper limit on the time between values: the firmware
; waits in POP with CS, LDAC and SCLK high.
;
; Facts relied on (TASK.md): KT22.1 (12 bits, natural binary, MSB first),
; KT22.2 (SDIN clocked on rising SCLK), KT22.4 (CS active low), KT22.5 (SCLK
; high before CS rises; mode 3), KT22.6 and KT22.7 (phase, setup and hold,
; CS-to-clock minimums: met with H >= 30 ns at the rates used), KT22.8 and
; KT22.9 (LDAC pulse width, spacing, never low while CS is low), KT22.10
; (CLR not driven), KT22.12 (exactly 12 clocks per CS-low window), KT22.13
; (decoder shows the code / 1000 V when CS rises).

        .equ CLK_HZ, 60000000
        .equ SCLK_HZ, 1000000
        .equ H, CLK_HZ / (2 * SCLK_HZ)      ; half SCLK period, cycles
        .assert H >= 10, "SCLK_HZ too fast for CLK_HZ: H must be >= 10 cycles"
        .assert H <= 65535, "SCLK_HZ too slow: H must fit the 16-bit timer"

        .equ SCLK, uo5
        .equ SDIN, uo6
        .equ CS,   uio4
        .equ LDAC, uio5

; ---------------------------------------------------------------- start-up
start:
        set   CS                    ; output register high first ...
        set   LDAC
        oen   CS                    ; ... then drive: never low
        oen   LDAC
        set   SCLK                  ; SCLK idles high (CS is high: ignored)
        ldw   r7, H                 ; timer period: half an SCLK period
        sett  r7
        waitd 1                     ; SCLK high at least H before any frame

; ---------------------------------------------------------------- one value
next:
        pop   r1                    ; code bits 11..8 in bits 3..0
        pop   r2                    ; code bits 7..0
        andi  r1, 0x0F
        swap  r1                    ; bits 11..8 now at 11..8
        or    r1, r2                ; r1 = 12-bit code
        shl   r1                    ; move bit 11 to bit 15
        shl   r1
        shl   r1
        shl   r1
        ldi   r3, 12                ; bit count
        clr   CS                    ; frame starts with SCLK high
        sett  r7                    ; tick grid starts at CS falling
bit:
        waitd 1
        clr   SCLK                  ; falling edge: SDIN may change now
        shl   r1                    ; C = next bit, MSB first
        wrc   SDIN
        waitd 1
        set   SCLK                  ; rising edge: the DAC samples SDIN
        djnz  r3, bit               ; flags untouched; 12 clocks
        waitd 1
        set   CS                    ; CS rises with SCLK high
        waitd 1
        clr   LDAC                  ; one LDAC pulse per frame
        waitd 1
        set   LDAC
        waitd 1                     ; LDAC high at least H before next CS fall
        jmp   next
