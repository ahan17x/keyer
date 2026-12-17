; miller.s - ISO/IEC 14443 Type A reader (PCD) to card line, modified Miller
; coding at fc/128 (106 kbit/s), as the logical modulation signal on one pin.
;
; What it does. Thread 0 only. Raises uo5 at reset (carrier on), then loops:
; pop a header h from the inbox; wait 5 bit times; send one frame as Miller
; pauses (uo5 low for about 2.5 us); wait out the closing Y; push h to the
; outbox; take the next frame.
;   h = 1..16: standard frame of the next h inbox bytes: start, per byte
;              8 data bits LSB first and an odd parity bit, end (K27.6).
;   h = 0:     short frame of the next byte's 7 low bits LSB first, no
;              parity (K27.7; bit 7 ignored; REQA is 0x26).
; Coding (K27.3, K27.5): logic 1 = X (pause half a bit in), logic 0 = Y (no
; pause) after a 1, Z (pause at the bit start) after a 0 or right after the
; start; start = Z; end = a logic 0 by the same rule, then Y.
;
; Pins. uo5 (pin 21) only: 1 = carrier on (idle), 0 = pause (K27.9).
; No other pin is driven.
;
; Host interface. Inbox 0: frames back to back, header h then data bytes.
; Outbox 0: h, pushed once the frame's last pause and closing Y are on the
; line.
;
; Timing. Timer period TP = 2 cycles. A half-bit is 64/fc = CLK_HZ*32/fc
; ticks (K27.2): HI whole ticks plus a 16-bit fraction FR carried in r6,
; so every pause start falls within one cycle of start + s * 64/fc
; (rule T3). The carry tick is spent in the pause, which therefore lasts
; PT or PT + 1 ticks: 2.50/2.53 us at 60 MHz, 2.48/2.52 us at 50 MHz
; (K27.4: 2.0 to 3.0 us). The first start pause comes 5 bit times (plus
; the header's arrival) after uo5's first rise; later start pauses come
; 7 to 7.5 bit times after the previous frame's last pause (T4: 4 to 12).
;
; Limits. The host must keep the inbox ahead of the line inside a frame
; (the task delivers a byte every 64 cycles; a byte lasts about 5000
; cycles). A blocking POP that does wait mid-frame would stretch that half
; bit. If the outbox is full, the PUSH waits between frames (line idle high).
; Clocks: CLK_HZ about 11 to 108 MHz (asserted below); the task uses 60
; and 50 MHz.
;
; Facts relied on (TASK.md): K27.1 (fc = 13.56 MHz), K27.2 (bit time
; 128/fc), K27.3 (X, Y, Z), K27.4 (pause 2.0 to 3.0 us), K27.5 (coding
; rules, start, end), K27.6 (standard frame, odd parity), K27.7 (short
; frame), K27.9 (1 = carrier on, 0 = pause).
;
; Registers: r0 data shift (with a sentinel bit), r1 scratch/level, r2 the
; previous bit (bit 0), r3 header h, r4 bytes left, r5 parity, r6 fraction
; accumulator, r7 FR.

        .equ CLK_HZ, 60000000
        .equ FC, 13560000               ; K27.1
        .equ TP, 2                      ; timer period, cycles per tick
        .equ HI, CLK_HZ * 32 / FC       ; whole ticks in a half-bit (64/fc)
        .equ FR, (CLK_HZ * 32 % FC) * 65536 / FC   ; fraction, 1/65536 tick
        .equ PT, CLK_HZ / 400000 / TP   ; pause, ticks (2.5 us)
        .equ RT, HI - PT                ; rest of the half-bit after the pause
        .equ GAP, 10                    ; half-bits of idle before a start
        .equ OUT, uo5

        .assert PT * TP * 1000000 >= 2 * CLK_HZ, "pause shorter than 2.0 us"
        .assert (PT + 1) * TP * 1000000 <= 3 * CLK_HZ, "pause longer than 3.0 us"
        .assert HI <= 255, "half-bit over 255 ticks"
        .assert RT >= 12, "too few slots between pauses at this clock (worst path 12 slots)"

reset:  set   OUT                       ; carrier on, first thing (T1)
        ldw   r7, FR
        ldi   r1, TP

main:   pop   r3                        ; header h (blocking: line idle high)
        sett  r1                        ; re-anchor the timer: NOW = DEADLINE = 0
        ldi   r4, GAP
idle:   waitd HI
        djnz  r4, idle
        ldw   r6, 0x8000                ; round the carried fraction
        ldi   r0, 0                     ; start = logic 0 after "0": Z
        ldi   r2, 0
        call  sendbit
        cmpi  r3, 0
        beq   short
        mov   r4, r3                    ; standard frame: h bytes
byte:   pop   r0                        ; data byte (present: the host runs ahead)
        ldih  r0, 1                     ; sentinel above bit 7
        ldi   r5, 1                     ; parity: 1 ^ (ones so far)
bit:    call  sendbit
        xor   r5, r0
        shr   r0
        cmpi  r0, 1
        bne   bit                       ; bound 8
        mov   r0, r5                    ; odd parity bit
        call  sendbit
        djnz  r4, byte                  ; bound 16
        bra   fend
short:  pop   r0
        andi  r0, 0x7F
        ori   r0, 0x80                  ; sentinel above bit 6
sbit:   call  sendbit
        shr   r0
        cmpi  r0, 1
        bne   sbit                      ; bound 7
fend:   ldi   r0, 0                     ; end: logic 0, then Y
        call  sendbit
        waitd RT                        ; to the end of the end bit
        waitd HI                        ; closing Y, first half
        waitd HI                        ; closing Y, second half
        push  r3                        ; frame done
        ldi   r1, TP
        jmp   main

; sendbit: one bit, b = r0 bit 0, previous bit r2 bit 0. On entry the
; deadline is RT ticks before this bit's start (the previous half-bit's
; pause has ended); on return the same holds for the next bit.
sendbit:
        mov   r1, r0
        or    r1, r2                    ; first half: pause iff b = 0 and prev = 0
        waitd RT                        ; timing: a POP before a data byte waits only if the host lets the inbox run dry mid-frame
        outr  OUT, r1
        add   r6, r7
        bcs   sb1
        waitd PT
        set   OUT
        bra   sb2
sb1:    waitd PT + 1
        set   OUT
sb2:    mov   r2, r0                    ; prev = b
        mov   r1, r0
        xori  r1, 1                     ; second half: pause iff b = 1
        waitd RT
        outr  OUT, r1
        add   r6, r7
        bcs   sb3
        waitd PT
        set   OUT
        ret
sb3:    waitd PT + 1
        set   OUT
        ret
