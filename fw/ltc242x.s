; ltc242x.s: Keyer as a Linear Technology LTC2422 (two-channel 20-bit ADC) in
; the data sheet's "internal serial clock, autostart conversion" mode. The
; converter (Keyer) drives all three lines: CS is held high during a
; conversion and falls when the result is ready, then Keyer clocks SCK itself
; and shifts the 24-bit result out on SDO, MSB first. One frame per host
; message; after the last message CS, SCK and SDO stay high.
;
; Pins (push-pull, all three driven high before they are enabled, so no edge
; from reset): CS = uio4, SCK = uio5, SDO = uio6. Other uio pins are left as
; inputs.
;
; Host interface: thread 0's inbox, 3 bytes per conversion result:
;   byte 0 bits 5:0 = code bits 21:16 (SIG, EXR, D19:16); bits 7:6 ignored
;   byte 1 = D15:8, byte 2 = D7:0. The outbox is not used.
; Frame k (k = 0 first after reset): bit 23 EOC = 0, bit 22 = k & 1 (channel),
; bits 21:0 = the code (KT53.1 KT53.2 KT53.3 KT53.4 KT53.5).
;
; Timing (every figure derived from CLK_HZ): the timer period is the SCK half
; period H = ceil(CLK_HZ / 76800) cycles (fEOSC = 307.2 kHz, SCK = fEOSC / 8
; = 38.4 kHz: KT53.14 KT53.15), 782 at 60 MHz, 652 at 50 MHz, 14 at 1 MHz.
; Every CS and SCK edge is the first instruction after a WAITD 1, so all lie
; on the tick grid.
;   - CS high for N = ceil(67.5 ms / H) half periods plus one before each CS
;     fall (67.53 ms at 60 MHz), counted from reset for the first frame
;     (KT53.12 KT53.17 KT53.25).
;   - CS fall: SCK and SDO (EOC = 0) fall in the same cycle (KT53.18 KT53.20).
;   - First SCK rise H after the CS fall (>= P / 2: KT53.23 KT53.24).
;   - 24 rises, period 2H (26.067 us at 60 MHz, 26.080 us at 50 MHz), duty
;     50% (KT53.7 KT53.16). SDO takes the next bit 2 cycles after each fall
;     (33 ns at 60 MHz, 40 ns at 50 MHz; KT53.6 KT53.21 KT53.22).
;   - After rise 24 SCK stays high; CS rises and SDO goes high together H
;     later (13.03 us at 60 MHz; KT53.8 KT53.9 KT53.12 KT53.13 KT53.19).
;   - The 24-bit frame lasts 48 H (0.626 ms); conversion plus frame is about
;     68.15 ms, under the 70 ms per message of T9 (KT53.30).
; Facts relied on: KT53.1-26 (KT53.26: the code range) and KT53.30.
;
; Limits: CLK_HZ above 537.6 kHz (H >= 8 cycles, room for the longest
; 5-slot path between two WAITD 1; an .assert stops a lower clock).
; At 1 MHz the SCK period is 28 us (half period rounded up to 14 cycles), so
; only the decode is right there, not T6's period window. A message whose
; bytes are not yet in the inbox delays the CS fall (CS stays high longer).
; Thread 1 is not used.

        .equ CLK_HZ, 60000000

        .equ CS,  4
        .equ SCK, 5
        .equ SDO, 6

        .equ HALF,  (CLK_HZ + 76799) / 76800           ; SCK half period, cycles
        .equ CSHI,  (CLK_HZ * 675 + 9999) / 10000      ; 67.5 ms in cycles
        .equ NHALF, (CSHI + HALF - 1) / HALF           ; half periods of CS high
        .equ NBIG,  NHALF / 255
        .equ NREM,  NHALF % 255

        .assert HALF <= 65535, "CLK_HZ too high for the 16-bit timer"
        .assert HALF >= 8, "CLK_HZ too low"
        .assert NBIG >= 1, "bad CS-high count"
        .assert NBIG <= 255, "bad CS-high count"

; r0 = 0x00 (CS, SCK, SDO low), r1 = 0x70 (all high), r2 = timer period,
; r3 = channel bit (0x00 or 0x40), r4 = counter, r5 = frame bits 23:8,
; r6 = frame bits 7:0 in its high byte, r7 = scratch

start:
        ldi   r1, 0x70
        outb  r1                ; uio_out CS, SCK, SDO = 1 (pads already high)
        outoe r1                ; then drive them: no edge
        ldi   r0, 0
        ldi   r3, 0
        ldw   r2, HALF

conv:                           ; CS high: a conversion runs
        sett  r2
        ldi   r4, NBIG
cwait:
        waitd 255
        djnz  r4, cwait
        waitd NREM

        pop   r5                ; byte 0 (blocks if the host has none yet)
        pop   r7                ; byte 1
        pop   r6                ; byte 2
        andi  r5, 0x3F          ; code 21:16 (bits 7:6 ignored)
        or    r5, r3            ; channel bit 22 (bit 6 of the high byte)
        swap  r5                ; r5 = 0 CH code21:16 | 0
        or    r5, r7            ; r5 = frame bits 23:8
        swap  r6                ; r6 = code 7:0 | 0
        xori  r3, 0x40          ; next frame's channel

        sett  r2                ; the frame's tick grid
        waitd 1
        outb  r0                ; CS falls; SCK and SDO (EOC = 0) fall with it
        shl   r6
        rcl   r5                ; drop bit 23 (EOC, already on SDO)
        ldi   r4, 23
bit:
        waitd 1
        set   SCK               ; rise j: the decoder samples bit 24 - j
        shl   r6
        rcl   r5                ; C = bit 23 - j
        waitd 1
        clr   SCK               ; fall j
        wrc   SDO               ; SDO = bit 23 - j, 2 cycles after the fall
        djnz  r4, bit
        waitd 1
        set   SCK               ; rise 24: SCK stays high
        waitd 1
        outb  r1                ; CS rises, SDO high (EOC = 1), H after rise 24
        jmp   conv
