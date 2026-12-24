; amulet_ascii.s: Keyer as the external processor (master) of an Amulet
; Easy GUI display, ASCII protocol (T2-60).
;
; What it does. Thread 0 takes Set byte / word / string variable messages
; from its inbox, sends each to the display as a command (the command byte
; as it is, every data byte as two upper-case ASCII hex digits, high nibble
; first; string characters as they are, then 0x00), then receives the
; display's answer and pushes every byte of it to the outbox: either F0
; alone (SlaveAckRsp) or the echo, as many bytes as the command, the first
; E5, E6 or E7. Then the next message. It never sends while an answer is
; due (half duplex).
;
; Pins. DIN, Keyer's TX: uo5 (pin 21), push-pull, idle high, set high by
; the first instruction. DOUT, Keyer's RX: ui3 (pin 11), idle high.
; Line: 115200 baud 8N1, LSB first, not inverted. Bit time
; TBIT = round(CLK_HZ / 115200) cycles (521 at 60 MHz, 434 at 50 MHz).
;
; Host interface (thread 0 only; thread 1 is not used):
;   inbox  D5 a v          set byte variable a to v.   Wire: D5 hex(a) hex(v)
;          D6 a h l        set word variable a.        Wire: D6 hex(a) hex(h) hex(l)
;          D7 a n c1..cn   set string variable a to n characters (n 1..18).
;                                                      Wire: D7 hex(a) c1..cn 00
;   outbox every byte of each answer, in order (F0, or the echo).
;
; Timing. Each transmitted frame starts with a SETT of TBIT; the line is held
; idle (high) one tick, then start bit, 8 data bits and stop bit are each one
; tick (WAITD 1), and the routine returns at the end of the stop bit. So the
; first start bit comes at least one bit time after DIN went high (T1), every
; edge of a frame is on the tick grid of its own start edge (T2), and frames
; are 11 bit times apart (T3). The receiver waits for DOUT low (start bit),
; restarts the timer at half a bit time and samples at the middle of every
; bit; it returns at the middle of the stop bit, so a next start bit right
; after the stop bit (0 idle) is still found. A command is sent only after
; the last byte of the previous answer (T4).
;
; Limits. No timeouts: a display that never answers leaves thread 0 waiting
; for a start bit. The message bytes are not checked (a command byte other
; than D5 or D6 is sent as D7). The answer is taken as F0 when its first byte
; is F0, else as an echo of the command's length. A PUSH to a full outbox or
; a POP from an empty inbox blocks; the host must drain the outbox while an
; answer longer than 16 bytes comes in. Clocks: 60 MHz (default) and 50 MHz
; are tested; the .assert below refuses a clock under about 4.6 MHz. 75 words.
;
; TASK.md facts relied on: KT60.1 (115200 8N1), KT60.13 (idle high),
; KT60.14 (LSB first), KT60.15 (10-bit frame), KT60.16 (stop bit 1),
; KT60.17 (start bit 0), KT60.2 and KT60.3 (master, half duplex),
; KT60.4 (echo or F0 alone), KT60.5 and KT60.6 (two upper-case hex digits
; per data byte, high nibble first), KT60.7 (D5 / D6 / D7 layouts, string
; terminated by 0x00), KT60.8 (answer opcodes E5 E6 E7), KT60.9 (string
; characters sent as they are).

        .equ CLK_HZ, 60000000
        .equ BAUD, 115200
        .equ TBIT, (CLK_HZ + BAUD / 2) / BAUD          ; cycles per bit
        .equ HALF, (CLK_HZ + BAUD) / (2 * BAUD)         ; cycles per half bit
        .equ TX, 21                                     ; uo5: DIN
        .equ RX, 11                                     ; ui3: DOUT
        .assert HALF >= 20, "clock too slow for 115200 baud"
        .assert TBIT <= 65535, "bit time does not fit the timer"

start:  set   TX                ; DIN idle high from the first slot (T1)
main:   pop   r0                ; command byte          ; waits for the host
        mov   r1, r0
        call  send
        ldi   r4, 2             ; D5: address, value
        ldi   r6, 5             ; answer length of the echo
        cmpi  r0, 0xD5
        beq   hexl
        ldi   r4, 3             ; D6: address, MS byte, LS byte
        ldi   r6, 7
        cmpi  r0, 0xD6
        beq   hexl
        ldi   r4, 1             ; D7: the address in hex, then the string
hexl:   pop   r2
        mov   r1, r2
        shr   r1
        shr   r1
        shr   r1
        shr   r1
        call  hexc              ; high nibble
        mov   r1, r2
        andi  r1, 0x0F
        call  hexc              ; low nibble
        djnz  r4, hexl          ; bound 3
        cmpi  r0, 0xD7
        bne   answer
        pop   r4                ; n, the string length
        mov   r6, r4
        addi  r6, 4             ; echo: D7, two address digits, n characters, 00
strl:   pop   r1
        call  send              ; the character as it is
        djnz  r4, strl          ; bound 18
        ldi   r1, 0
        call  send              ; the terminator
answer: call  rxbyte
        push  r1
        cmpi  r1, 0xF0
        beq   main              ; SlaveAckRsp: F0 alone
rxl:    dec   r6
        beq   main              ; every byte of the echo received
        call  rxbyte
        push  r1
        bra   rxl               ; bound 22

; hexc: r1 = nibble 0..15; sends its ASCII hex digit (upper case), then
; returns from send.
hexc:   cmpi  r1, 10
        bcs   hx1
        addi  r1, 7             ; 'A' - '0' - 10
hx1:    addi  r1, 0x30
; send: r1[7:0] = byte; one 8N1 frame on TX, preceded by one bit time idle.
; Returns at the end of the stop bit. Uses r1, r3, r7.
send:   ldw   r7, TBIT
        sett  r7
        waitd 1                 ; one bit time of idle before the start bit
        clr   TX                ; start bit
        ldi   r3, 8
sb:     shr   r1                ; C = next bit, LSB first
        waitd 1
        wrc   TX
        djnz  r3, sb
        waitd 1
        set   TX                ; stop bit
        waitd 1                 ; end of the stop bit
        ret

; rxbyte: waits for a start bit on RX, returns the byte in r1 at the middle
; of the stop bit. Uses r1, r3, r5.
rxbyte: ldw   r5, HALF
        ldi   r3, 8
        wt0   RX                ; start bit (level, so a late look still finds it)
        sett  r5
        waitd 1                 ; middle of the start bit
rb:     waitd 2                 ; middle of the next data bit
        rdc   RX
        rcr   r1                ; bit into r1[15], LSB first ends in r1[8]
        djnz  r3, rb
        waitd 2                 ; middle of the stop bit
        swap  r1
        andi  r1, 0xFF
        ret
