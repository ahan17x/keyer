; sda2506.s: Keyer as control processor for a Siemens SDA 2506-5 serial EEPROM
; (128 x 8 bit). Thread 0 only.
;
; What it does. Executes host commands from thread 0's inbox, in order, back to back:
;   0x80|A, V   store byte V at address A (0..127): 16 control bits V0..V7, A0..A6,
;               CB=1 (K28.3); D=1, CE# fall, start pulse, 11 ms, CE# rise (erase,
;               K28.4/K28.5/K28.7); D=0, CE# fall, start pulse, 11 ms, CE# rise (write
;               with no new bits, K28.6); D released.
;   A (bit 7=0) read address A: 8 control bits A0..A6, CB=0 (K28.2); D released,
;               CE# fall, 8 CLK pulses, the bit after each fall sampled 5 us after it,
;               LSB first (K28.8, K28.10); CE# rise; the byte pushed to thread 0's outbox.
;   Between commands: CE# high, CLK low, D released.
;
; Pins. CLK = uo5 (pin 21), CE# = uo6 (pin 22), D = uio4 (pin 4) open drain (OD 4),
; pulled up externally; the EEPROM drives D (open drain) during a read.
;
; Host interface. Thread 0 inbox: commands above. Thread 0 outbox: one byte per read.
; Thread 1 is unused.
;
; Timing (K28.9, TASK timing table), on a 5 us tick, TICK = CLK_HZ / 200000 cycles:
;   a control bit is D change, 1 tick, CLK high 2 ticks, CLK low 1 tick (20 us);
;   D changes 5 us after CLK falls and 5 us before it rises;
;   last CLK fall to CE# fall 10 us (D set 5 us before CE# falls);
;   CE# fall to first CLK rise 10 us; start pulse 10 us high;
;   start pulse fall to CE# rise 2200 ticks = 11.0 ms (judged 10.0 to 12.0 ms);
;   erase CE# rise to D low 5 us, D low to write CE# fall 5 us;
;   read pulses 10 us high, 10 us low, D sampled 5 us after each fall;
;   last read pulse fall to CE# rise 10 us; every CE# rise is followed by 5 us with
;   no D edge and no CLK edge.
; At reset the first pin action is CE# high (CLK stays low, D released), then one tick
; before any D or CLK edge.
;
; Limits. Addresses are taken mod 128 (bit 7 selects the command). A store blocks on
; the second inbox byte. Reads block if the outbox is full (16 bytes), at idle.
; Runs at any CLK_HZ with CLK_HZ / 200000 >= 10 (2 MHz and up) and <= 65535 cycles.
;
; Facts relied on: K28.1 to K28.11 of TASK.md (K28.9 timing table, the reset section).

        .equ CLK_HZ, 60000000
        .equ TICK, CLK_HZ / 200000          ; 5 us in core cycles
        .assert TICK >= 10, "CLK_HZ below 2 MHz: the 5 us tick is too short for the bit loops"
        .assert TICK <= 65535, "CLK_HZ too high for a 16-bit timer period"

        .equ CLK, 21                        ; uo5
        .equ CE,  22                        ; uo6, active low
        .equ D,   4                         ; uio4, open drain

        .equ PROG_LOOPS, 10                 ; 10 x 220 ticks = 2200 ticks = 11 ms
        .equ PROG_TICKS, 220

start:  set   CE                            ; first pin action: CE# high, CLK low
        od    D                             ; D open drain, released
        ldw   r7, TICK
        sett  r7
        waitd 1                             ; 5 us after the CE# rise before any edge

main:   pop   r0                            ; command
        cmpi  r0, 0x80
        bcs   read

; ---- store: erase then write
        pop   r1                            ; V
        mov   r2, r0
        swap  r2                            ; 0x8000 | A << 8: A0..A6 then CB = 1
        or    r1, r2                        ; V0..V7, A0..A6, CB=1, LSB first
        shr   r1                            ; C = first bit
        ldi   r2, 16
        sett  r7                            ; re-anchor the tick grid
        call  sendbits                      ; returns 5 us after the last CLK fall
        set   D                             ; D = 1: erase (already 1 after CB = 1)
        waitd 1
        clr   CE                            ; CE# fall, 10 us after the last CLK fall
        waitd 2
        call  program                       ; start pulse, 11 ms, CE# rise
        waitd 1
        clr   D                             ; D = 0: write
        waitd 1
        clr   CE                            ; CE# fall, write with no new bits
        waitd 2
        call  program
        waitd 1
        set   D                             ; release D, 5 us after CE# rise
        waitd 1
        jmp   main

; ---- read
read:   mov   r1, r0                        ; A0..A6, CB = 0
        shr   r1                            ; C = first bit
        ldi   r2, 8
        sett  r7                            ; re-anchor the tick grid
        call  sendbits                      ; returns 5 us after the last CLK fall
        set   D                             ; release D before CE# falls
        waitd 1
        clr   CE                            ; CE# fall, 10 us after the last CLK fall
        ldi   r2, 8
        waitd 2
rdbit:  set   CLK                           ; read pulse
        waitd 2
        clr   CLK                           ; EEPROM puts the next bit on D
        waitd 1
        rdc   D                             ; sample 5 us after the fall
        rcr   r0                            ; LSB first: ends in r0[15:8]
        waitd 1
        djnz  r2, rdbit                     ; bound 8
        set   CE                            ; CE# rise, 10 us after the last fall
        swap  r0                            ; byte read in r0[7:0]
        waitd 1                             ; 5 us quiet after CE# rise
        push  r0
        jmp   main

; ---- sendbits: r2 bits of r1, LSB first, the first already in C.
; Entered right after a SETT or a WAITD; returns 1 tick after the last CLK fall.
sendbits:
        wrc   D                             ; D = bit (CLK low)
        waitd 1
        set   CLK                           ; control bit clocked in on the rise
        waitd 2
        clr   CLK
        shr   r1                            ; next bit into C (DJNZ keeps flags)
        waitd 1
        djnz  r2, sendbits                  ; bound 16
        ret

; ---- program: start pulse, 2200 ticks, CE# rise. Entered 2 ticks after CE# fell.
program:
        set   CLK                           ; start pulse
        waitd 2
        clr   CLK                           ; programming starts at this fall
        ldi   r3, PROG_LOOPS
pwait:  waitd PROG_TICKS
        djnz  r3, pwait                     ; bound 10
        set   CE                            ; programming ends, 11.0 ms after the fall
        ret
