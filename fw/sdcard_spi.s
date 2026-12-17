; sdcard_spi.s: Keyer as the host (SPI master, mode 0) of an SD memory card in SPI mode.
;
; What it does. Raises CS and MOSI, clocks 80 SCK cycles (ten 0xFF bytes) with
;   CS and MOSI high (KT7.14), then runs the commands thread 0's inbox
;   describes, one transaction per command (KT7.1, KT7.16): CS falls, the
;   6-byte command token 0x40|index, the 4 argument bytes, CRC7<<1|1 (KT7.4,
;   CRC7 x^7+x^3+1 from 0, KT7.3), then 0xFF bytes until the first byte read
;   with bit 7 = 0 (R1, KT7.6, KT7.12), which goes to the outbox. For a write
;   command (W): one 0xFF (NWR), the start token 0xFE, the n data bytes and
;   their CRC16 (x^16+x^12+x^5+1 from 0, high byte first, KT7.7 to KT7.10);
;   the next byte is the data response, pushed & 0x1F; then 0xFF while the
;   card reads 0x00 (busy). After the card's last byte one more 0xFF
;   (KT7.15), then CS rises. MOSI is 0xFF in every byte that is not command,
;   token, data or CRC.
;
; Pins. CS = uo5, SCK = uo6, MOSI = uo7 (card DataIn), MISO = ui3 (card
;   DataOut). SPI mode 0, MSB first (KT7.7, KT7.11): MOSI changes just after
;   the falling edge (SCK low), MISO is sampled one slot after the rising
;   edge is on the pad. SCK = CLK_HZ / (2 * HALF) = 250 kHz: every high and
;   low phase is HALF = CLK_HZ/500000 cycles (2 us) or longer (KT7.13).
;   MOSI and CS change only while SCK is low, at least one HALF (2 us)
;   before the next rising edge; CS changes one HALF after the last falling
;   edge, and stays high at least 2 HALF between transactions.
;
; Host interface (thread 0). Inbox: per command, byte 0 = W<<7 | index
;   (bits 5:0; bit 6 ignored), 4 argument bytes MSB first, and if W a count
;   n (1 to 8; up to 255 works, 0 is not allowed) then n data bytes. Outbox: R1 of every
;   command; after a W command's R1 its data response & 0x1F.
;
; Limits. Thread 0 only; the inbox is read with blocking POP, the data bytes
;   while CS is low (SCK held low: a gap between bytes). R1 is polled for at
;   most 16 bytes; if none arrives the last byte read (0xFF) is pushed as R1.
;   Busy is polled without a limit. Needs HALF >= 16 cycles (CLK_HZ >= 8 MHz).
;   Runs at 60, 50 and 24 MHz.
;
; TASK.md facts: KT7.1, KT7.3, KT7.4, KT7.6, KT7.7, KT7.8, KT7.9, KT7.10,
;   KT7.11, KT7.12, KT7.13, KT7.14, KT7.15, KT7.16, KT7.17.
;
; Registers: r0 byte out/in, r1 CRC, r2 command byte 0, r3 counter,
;   r4 scratch, r5 CRC polynomial, r6 bit counter, r7 HALF.

        .equ CLK_HZ, 60000000
        .equ HALF, CLK_HZ / 500000      ; cycles per SCK half period (2 us)
        .assert HALF >= 16, "SCK half period too short for the bit loop"
        .assert HALF < 32768, "SCK half period does not fit the timer"
        .equ CS, uo5
        .equ SCK, uo6
        .equ MOSI, uo7
        .equ MISO, ui3
        .equ R1_POLL, 16                ; bytes polled for R1 (NCR is 1 to 8)

start:
        set   CS                        ; CS and MOSI high before any SCK edge
        set   MOSI
        ldw   r7, HALF
        ldi   r3, 10                    ; 80 clocks with CS and MOSI high
init:
        ldi   r0, 0xFF
        call  xfer
        djnz  r3, init

; ---- one command per transaction
main:
        waitd 1                         ; one HALF after the last falling edge
        set   CS
        waitd 2                         ; CS high for at least 2 HALF
        pop   r2                        ; byte 0: W, index
        clr   CS
        ldi   r1, 0                     ; CRC7 register, kept as crc7 << 9
        ldw   r5, 0x1200                ; x^3 + 1, aligned to bit 15
        mov   r0, r2
        andi  r0, 0x3F
        ori   r0, 0x40                  ; start bit 0, transmission bit 1
        call  crcx
        ldi   r3, 4
arg:
        pop   r0                        ; argument, MSB first
        call  crcx
        djnz  r3, arg
        mov   r0, r1
        swap  r0                        ; crc7 << 1
        ori   r0, 1                     ; end bit
        call  xfer
        ldi   r3, R1_POLL
poll:
        ldi   r0, 0xFF
        call  xfer
        cmpi  r0, 0x80
        bcs   gotr1                     ; bit 7 = 0: R1
        djnz  r3, poll
gotr1:
        push  r0
        cmpi  r2, 0x80
        bcs   tail                      ; no data block
        ldi   r0, 0xFF                  ; NWR
        call  xfer
        ldi   r0, 0xFE                  ; start block token
        call  xfer
        pop   r3                        ; n
        ldi   r1, 0                     ; CRC16 register
        ldw   r5, 0x1021
data:
        pop   r0
        call  crcx
        djnz  r3, data
        mov   r0, r1
        swap  r0
        andi  r0, 0xFF                  ; CRC16 high byte
        call  xfer
        mov   r0, r1
        andi  r0, 0xFF                  ; CRC16 low byte
        call  xfer
        ldi   r0, 0xFF                  ; data response
        call  xfer
        andi  r0, 0x1F
        push  r0
busy:
        ldi   r0, 0xFF
        call  xfer
        or    r0, r0
        beq   busy                      ; 0x00: card busy
tail:
        ldi   r0, 0xFF                  ; one more byte after the card's last
        call  xfer
        jmp   main

; ---- crcx: r1 = CRC(r1, byte r0) with polynomial r5 (MSB-aligned), then xfer
crcx:
        mov   r4, r0
        swap  r4
        xor   r1, r4
        ldi   r6, 8
crcb:
        shl   r1
        bcc   crcn
        xor   r1, r5
crcn:
        djnz  r6, crcb

; ---- xfer: send byte r0 (< 256) MSB first, return the byte read in r0.
; SCK is low on entry and on exit; the low phase before the first rising edge
; lasts at least HALF from here. Uses r6.
xfer:
        swap  r0                        ; byte in bits 15:8
        sett  r7                        ; first tick HALF cycles from now
        ldi   r6, 8
        shl   r0                        ; C = bit 7
xbit:
        wrc   MOSI                      ; SCK low: MOSI = next bit
        waitd 1                         ; low phase
        set   SCK
        nop                             ; sample MISO after the rising edge
        rdc   MISO
        rcl   r0                        ; bit 0 = MISO, C = next bit out
        waitd 1                         ; high phase
        clr   SCK
        djnz  r6, xbit
        ret
