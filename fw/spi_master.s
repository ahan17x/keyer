; SPI master, mode 0 (CPOL=0, CPHA=0), MSB first, one thread.
; Host protocol on the inbox: [N] [N bytes]  -> CS_n low, N transfers, CS_n high.
; Every received byte is pushed to the outbox.
;
; SPI_HALF = half an SCK period in core cycles. Minimum 10 (the low half of
; the loop is 5 slots), so SCK <= clk / 20. At 10 and 11 the wait before
; CS_n rises is reached one slot after its tick on every frame (6 slots from
; the last SCK fall against 5): it completes at once and CS_n rises 12
; cycles after SCK fell, not on the tick grid; SCK is already low and the
; next frame restarts the timer (SETT), so nothing else moves. From 12 up
; it is on the grid.
;
; SPI_HALF is derived from CLK_HZ (set at load time, DECISIONS D-063) and
; SPI_HZ, the fastest SCK wanted, rounded up so SCK is never faster:
; SPI_HZ 2 MHz gives 13 at 50 MHz (1.92 MHz) and 15 at 60 MHz (2 MHz).

.equ CLK_HZ, 60000000   ; default the hardened clock (D-066); keyerasm -D sets another (D-063)
.equ SPI_HZ, 2000000
.equ SPI_HALF, (CLK_HZ + 2 * SPI_HZ - 1) / (2 * SPI_HZ)
.assert SPI_HALF >= 10, "spi_master.s: SPI_HALF below 10 (SPI_HZ above clk / 20)"
.equ SCK,  uo3
.equ MOSI, uo4
.equ CSN,  uo5
.equ MISO, ui4

spi_init:
        ldw   r1, SPI_HALF
        sett  r1
        set   CSN
        clr   SCK
        clr   MOSI
spi_frame:
        pop   r3                ; N
        cmpi  r3, 0
        beq   spi_frame
        clr   CSN
        sett  r1                ; fresh timer phase for the frame
spi_byte:
        pop   r0
        swap  r0                ; byte into bits 15:8 so RCL delivers the MSB first
        ldi   r2, 8
        ldi   r4, 0
        sett  r1                ; restart the half-period timer so the first
spi_bit:                        ; high phase is a full half period
        rcl   r0                ; C = next bit out
        wrc   MOSI
        waitd 1                   ; half period with SCK low
        set   SCK
        rdc   MISO              ; sample on the rising edge
        rcl   r4                ; collect, MSB first
        waitd 1                   ; half period with SCK high
        clr   SCK
        djnz  r2, spi_bit
        push  r4
        dec   r3
        bne   spi_byte
        waitd 1                   ; timing: PUSH blocks only while the host leaves the outbox full; SCK is low then and CSN just rises later. At SPI_HALF 10 and 11 this wait is always one slot late (header): CSN rises 12 cycles after SCK fell
        set   CSN
        bra   spi_frame
