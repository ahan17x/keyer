; ad79x0.s: Keyer as an AD7920 12-bit ADC, SPI slave (T2-40).
;
; What it does. For each conversion the SPI master frames with CS, Keyer
; shifts out 16 bits on SDATA, MSB first: four leading zeros, then the
; 12-bit result the host queued (KT40.1). The first leading zero is on the
; line from CS falling (SDATA is already 0); each SCLK falling edge puts out
; the next bit (KT40.6), so rising edge k reads bit k (KT40.9, KT40.18:
; mode 0). The 16th falling edge returns SDATA to 0, which stands in for
; three-state (KT40.10, KT40.11). SDATA is 0 from reset and while CS is high.
;
; Pins. CS = ui3 (pin 11), input, active low. SCLK = ui4 (pin 12), input.
; SDATA = uo5 (pin 21), output. Nothing else is touched.
;
; Host interface. Thread 0 only. Inbox, two bytes per conversion, in
; conversion order: first byte bits 3:0 = result bits 11:8 (bits 7:4
; ignored), second byte = result bits 7:0. Both are popped right after CS
; falls (conversion k's bytes are in the inbox by then), exactly two per
; conversion. The outbox is not used.
;
; Timing. Pure edge-driven: no timer, no WAITD, so nothing depends on
; CLK_HZ. A bit change lands 4 to 6 core cycles after its SCLK falling edge
; (two-cycle synchroniser, the WTF slot, the WRC slot): at least 1 cycle
; (t7, KT40.7) and within the judge's 250 ns at 60 MHz (15 cycles) and
; 50 MHz (12 cycles), which replaces t4 (KT40.8). CS falling to the first
; SCLK wait is 9 slots (18 cycles); the master's first falling edge is one
; SCLK period after CS falls.
;
; Limits. Assumes the judge's master: CS never rises before the 16th
; falling edge (KT40.12), exactly 16 SCLKs per conversion (KT40.10), SCLK
; low at least ~10 cycles and each half period long enough for the 3-slot
; bit loop (SCLK up to about CLK_HZ / 12; the runs use 1 MHz and 20 kHz,
; KT40.5, KT40.13, KT40.14). At the 6 MHz RTL clock 250 ns is 1.5 cycles,
; so only the decode (not the 250 ns limit) can hold there.
; The host never sends 4095 (KT40.17); ad79x0 shows the bits as a voltage
; (KT40.16).
;
; Facts relied on: KT40.1, KT40.5, KT40.6, KT40.7, KT40.8, KT40.9, KT40.10,
; KT40.11, KT40.12, KT40.13, KT40.14, KT40.16, KT40.17, KT40.18.

        .equ  CLK_HZ, 60000000  ; unused: the slave is timed by the master's edges
        .equ  CS, 11            ; ui3
        .equ  SCLK, 12          ; ui4
        .equ  SDATA, 21         ; uo5

start:  clr   SDATA             ; 0 from reset (already 0 by reset)
        wt1   CS                ; the synchroniser may show CS low at first: wait for high
conv:   wtf   CS                ; conversion starts; SDATA (first leading zero) is 0
        pop   r0                ; result bits 11:8 in 3:0
        pop   r1                ; result bits 7:0
        andi  r0, 0x0F
        swap  r0                ; r0 = result[11:8] << 8
        or    r0, r1            ; r0 = 0000 rrrr rrrr rrrr: the 16 bits to send
        shl   r0                ; bit 1 (a leading zero) is already on the line
        ldi   r2, 16            ; falling edges 1 to 16
bit:    shl   r0                ; C = the next bit (a shifted-in 0 after edge 16)
        wtf   SCLK
        wrc   SDATA             ; falling edge k puts out bit k + 1; edge 16 puts out 0
        djnz  r2, bit           ; DJNZ leaves C alone
        bra   conv
