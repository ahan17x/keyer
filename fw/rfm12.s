; rfm12.s: Keyer (thread 0) drives a HopeRF RFM12B (Si4421) transmitter over SPI.
;
; What it does. Keyer is the SPI master (mode 0: SCK idles low, the module
; takes SDI on SCK's rise, MSB first, 16-bit commands, KT12.1). Start-up,
; once: Status Read 0000h (clears POR, KT12.4), 8017h (Configuration: TX
; register off, 433 MHz, 12.0 pF, KT12.5), 8209h (Power: crystal on, KT12.6),
; C6xxh with xx = RATE (Data Rate, KT12.7), 9850h (TX config, M = 5, full
; power, KT12.8). Per message: 8097h (el = 1), 8239h (et = 1, the module
; preloads AAh AAh), then per frame byte b: Status Read until RGIT (bit 15)
; is 1, then B8bbh (TX register write, KT12.9); then Status Read until RGIT
; is 1 again (everything up to SUM has gone out), 8209h (et = 0), 8017h
; (el = 0) (KT12.10). Frame: AAh AAh AAh 2Dh D4h (default sync, KT12.12),
; LEN, payload, SUM, AAh (dummy). SUM = (LEN + payload bytes) mod 256
; (KT12.15). No Axxxh or CExxh is sent (KT12.13, KT12.18). Only bit 15 of a
; status word is tested (bits 14 and 13 may be set).
;
; Pins. nSEL = uio4 (pin 4, push-pull output, set high before OEN so it never
; pulses low at start-up), SCK = uo5 (pin 21), SDI = uo6 (pin 22), SDO = ui3
; (pin 11, input). Every nSEL low period carries exactly 16 SCK pulses; SCK
; is low at both nSEL edges; one pin write per slot meets every KT12.2
; minimum (SCK high 1 slot, low 4 slots; SDI written 1 slot before each SCK
; rise and held 4 slots after it). SDO is sampled with one instruction
; between nSEL's fall and the read (bit 15 is out from nSEL's fall, KT12.3;
; the pin synchroniser needs the extra slot).
;
; Host interface (thread 0). Inbox: first one byte RATE, then messages, each
; LEN (1 to 16) and LEN payload bytes. After a message's last command (8017h)
; has ended with nSEL high, LEN is pushed to the outbox.
;
; Limits. LEN 1 to 16 (LEN 0 is sent as an empty frame and pushes 0). No
; timer is used: the module's 250 us start-up (KT12.11) and every byte time
; are waited for by polling RGIT, so nothing depends on CLK_HZ. A 16-bit
; command holds nSEL low 83 slots (166 cycles) and takes 86 slots with its
; call and return; a byte write follows RGIT's rise
; within at most three commands (about 520 cycles), which must be shorter
; than one byte time (KT12.7): CLK_HZ at least 3.3 MHz at RATE 06h, at
; least 80 kHz at RATE A3h. Payload bytes are popped while the frame is
; being sent: the host must keep the inbox ahead of the transmitter (a POP
; that blocks for more than a byte time underruns the module).
;
; Facts relied on: KT12.1, KT12.2, KT12.3, KT12.4 to KT12.9 (command words),
; KT12.10 (TX sequence and module model), KT12.11, KT12.12, KT12.13,
; KT12.14, KT12.15, KT12.18 (16 clocks per nSEL low period).

        .equ  CLK_HZ, 60000000      ; no timing is derived from it (see Limits)

        .equ  NSEL, 4               ; uio4
        .equ  SDO, 11               ; ui3
        .equ  SCK, 21               ; uo5
        .equ  SDI, 22               ; uo6

; registers: r0 command word (shifted out), r1 byte to write, r2 SDO bit 15
; of the reply, r3 bit counter, r4 LEN, r5 SUM, r6 payload counter, r7 saved LR

start:  set   NSEL                  ; nSEL high before it is driven
        oen   NSEL
        clr   SCK
        clr   SDI
; start-up
        ldi   r0, 0                 ; Status Read: clears POR
        call  cmd
        ldw   r0, 0x8017            ; Configuration: el = 0
        call  cmd
        ldw   r0, 0x8209            ; Power: crystal on, et = 0
        call  cmd
        pop   r0                    ; RATE
        ldih  r0, 0xC6              ; Data Rate C6xxh
        call  cmd
        ldw   r0, 0x9850            ; TX configuration
        call  cmd

msg:    pop   r4                    ; LEN
        ldw   r0, 0x8097            ; el = 1
        call  cmd
        ldw   r0, 0x8239            ; et = 1: the module preloads AAh AAh
        call  cmd
        mov   r5, r4                ; SUM = LEN
        ldi   r1, 0xAA              ; preamble
        call  wb
        call  wb
        call  wb
        ldi   r1, 0x2D              ; sync word
        call  wb
        ldi   r1, 0xD4
        call  wb
        mov   r1, r4                ; LEN
        call  wb
        mov   r6, r4
        cmpi  r6, 0
        beq   sum
pay:    pop   r1                    ; payload byte
        add   r5, r1
        call  wb
        djnz  r6, pay
sum:    mov   r1, r5                ; SUM (wb keeps the low byte)
        andi  r1, 0xFF
        call  wb
        ldi   r1, 0xAA              ; dummy
        call  wb
drain:  ldi   r0, 0                 ; Status Read until RGIT: SUM has gone out
        call  cmd
        cmpi  r2, 0
        beq   drain
        ldw   r0, 0x8209            ; et = 0
        call  cmd
        ldw   r0, 0x8017            ; el = 0
        call  cmd
        push  r4                    ; LEN to the host, nSEL is high
        jmp   msg

; wb: Status Read until RGIT = 1, then B8xxh with xx = r1[7:0].
wb:     rdlr  r7
wb1:    ldi   r0, 0
        call  cmd
        cmpi  r2, 0
        beq   wb1
        mov   r0, r1
        ldih  r0, 0xB8
        call  cmd
        jmpr  r7

; cmd: one 16-bit command r0, MSB first, nSEL framed. Returns r2 = SDO at
; nSEL's fall (bit 15 of the reply). SCK low at both nSEL edges.
cmd:    clr   NSEL
        ldi   r3, 16                ; the slot between nSEL's fall and the read
        inr   r2, SDO               ; reply bit 15
cbit:   shl   r0                    ; C = next bit
        wrc   SDI
        set   SCK                   ; module samples SDI
        clr   SCK
        djnz  r3, cbit
        set   NSEL
        ret
