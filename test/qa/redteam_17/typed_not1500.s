; st7735.s: Keyer as the microcontroller writing to a Sitronix ST7735 TFT
; controller over its 4-line serial interface (write only, no reads).
;
; What it does. Thread 0 reads transactions from its inbox: N, CMD, P1..PN
; (N = 0..255 parameter bytes). For each: CS falls, CMD goes out with DC low,
; P1..PN with DC high, all in one CS-low window, CS rises, then CMD is pushed
; to the outbox. Then the next transaction. Bytes are sent MSB first, SPI
; mode 0 (SCK idles low, MOSI changes while SCK is low, the chip samples on
; the rising edge).
;
; Pins (bench set):
;   CS   (CSX)  uio4  pin 4   push-pull, driven high at start (SET then OEN)
;   SCK  (SCL)  uo5   pin 21  idles low
;   MOSI (SDA)  uo6   pin 22
;   DC   (D/CX) uo7   pin 23  low = command, high = parameter
;
; Host interface (thread 0): inbox N, CMD, P1..PN, repeated; outbox gets CMD
; after each transaction's CS rises. Thread 1 is not used.
;
; Timing. H = CLK_HZ / (2 * SCK_HZ) cycles is the timer period; every SCK
; half period is one tick (WAITD 1), so high and low times inside a byte are
; H (within the one-cycle slot quantisation for odd H). Each byte restarts the
; timer (SETT) after its data is in hand, so a late inbox byte only stretches
; the SCK-low gap between bytes, never a bit. Per byte:
;   SETT, MOSI = b7 (H before the first rising edge; DC and CS were set
;   before the SETT, so they lead by H too), then per bit: rise, H, fall,
;   next MOSI on the fall + 3 slots, H; after the 8th fall one more tick (H)
;   before DC or CS may change (K20.13, K20.14). Between bytes SCK stays low
;   at least 2H; CS stays high at least H between transactions (SETT + WAITD).
;   About 17H + 12 cycles a byte and 2H + 20 cycles a transaction.
;
; Limits: SCK_HZ such that H >= 12 cycles (the assert below; at H < 12 the
; MOSI setup of H/2 would not hold). At most 255 parameters per transaction.
; The timer period must fit 16 bits (H <= 65535).
;
; Facts relied on (TASK.md): K20.1 (four lines), K20.2 (DC low = command,
; high = parameter), K20.3 (MSB first), K20.4 (SDA sampled on SCL rising),
; K20.5 and K20.13 (DC held past the 8th falling edge), K20.6 and K20.7 (CS
; falls to start, stays low across the transaction's bytes), K20.8 to K20.11
; (minima, all far below H), K20.12 (SCL stops between bytes), K20.14 (CS
; still low at the last falling edge).

        .equ CLK_HZ, 60000000
        .equ SCK_HZ, 1000000
        .equ ZZ, not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not not 1
        .equ H, CLK_HZ / (2 * SCK_HZ)
        .assert H >= 12, "SCK_HZ too high for this clock: H must be at least 12 cycles"
        .assert H <= 65535, "SCK_HZ too low: H must fit the 16-bit timer period"

        .equ CS, uio4
        .equ SCK, uo5
        .equ MOSI, uo6
        .equ DC, uo7

; registers: r0 byte being shifted (in r0[15:8]), r2 bit count,
; r3 parameters left, r4 command (for the outbox), r7 = H

start:
        set   CS                ; CS high before it is driven
        oen   CS
        clr   SCK
        clr   MOSI
        clr   DC
        ldw   r7, H

next:
        pop   r3                ; N
        pop   r4                ; CMD
        clr   DC                ; command byte
        clr   CS                ; CS falls (>= H before the first rising edge)
        mov   r0, r4
        call  sendbyte
        cmpi  r3, 0
        beq   endtx
        set   DC                ; parameters (>= H after the command's 8th fall)
param:
        pop   r0
        call  sendbyte
        djnz  r3, param
endtx:
        set   CS                ; CS rises >= H after the last falling edge
        sett  r7                ; CS high for at least H
        waitd 1
        push  r4                ; CMD to the outbox
        jmp   next

; sendbyte: send r0[7:0] MSB first. DC and CS already set. Returns H after the
; 8th falling edge with SCK low. Uses r0, r2.
sendbyte:
        swap  r0                ; byte into r0[15:8]
        ldi   r2, 8
        sett  r7                ; anchor: tick every H cycles from here
bit:
        shl   r0                ; C = next bit
        wrc   MOSI
        waitd 1                 ; end of the low half
        set   SCK               ; rising edge
        waitd 1                 ; end of the high half
        clr   SCK               ; falling edge
        djnz  r2, bit
        waitd 1                 ; DC, MOSI and CS hold H past the 8th fall
        ret
