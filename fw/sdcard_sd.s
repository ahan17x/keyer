; sdcard_sd.s: SD card host in SD bus mode (sigrok sdcard_sd), CLK and CMD only.
;
; What it does. After reset it gives 80 clocks with CMD released (high), then
; runs the host's commands in order: for each, a 48-bit command (start 0,
; transmission 1, index, 32-bit argument, CRC7 computed in firmware, end 1)
; on CMD, MSB first; then, if the command has a response, it clocks on until
; the card's start bit (looked for at the 1st to 65th rising edge after the
; end bit) and reads the 48- or 136-bit response at the rising edges. Every
; command, response or give-up is followed by 10 clocks with CMD high. While
; the inbox is empty (and while it computes the CRC7) the clock stops, low.
;
; Pins. CLK = uo5 (pin 21), low from reset. CMD = uio4 (pin 4), push-pull:
; its output register is set to 1 at reset while the pin is still an input,
; the driver is enabled (OEN) only for the 48 bits of a command and released
; (OEF) just after the falling edge that follows the end bit; the pull-up
; holds it high otherwise. No other pin is touched.
;
; Host interface (thread 0). Inbox, 5 bytes per command: kind << 6 | index,
; then the argument MSB first. kind 0: no response; kind 1: 48-bit response,
; 6 bytes to the outbox; kind 2 (and 3): 136-bit response, 17 bytes. The
; bytes are the bits read at the rising edges, MSB first, start bit = bit 7
; of the first byte. No start bit by the 65th rising edge: one byte 0xFF.
;
; Timing. One CLK phase is H = CLK_HZ / 500000 cycles (250 kHz). Each phase
; restarts the timer (SETT) one slot after the CLK edge, with period
; H - 6, so a phase is exactly H cycles (H + 2 for the low phase in which a
; response byte is pushed); a phase can only get longer, never shorter, if
; the work in it overruns (low core clocks) or the outbox is full. CMD is
; written 4 slots after the falling edge (rule 3) and read 2 slots after
; the rising edge (the card changes CMD only after falling edges).
;
; Limits. The outbox is 16 bytes and a 136-bit response is 17: the host must
; drain it while the response comes in (a full outbox stretches that low
; phase, it does not lose a byte). The response is passed on unchecked
; (K29.2). Below CLK_HZ = 4 MHz the clock runs slower than 250 kHz.
;
; Facts relied on (TASK.md): K29.1, K29.4 (command format), K29.2 (response
; lengths), K29.3 (CRC7), K29.5 (<= 400 kHz, clock may stop), K29.6 (phase
; and set-up/hold), K29.8 (74 clocks before the first command), K29.9,
; K29.10 (push-pull with pull-up, turn-taking), K29.12 (start bit 2 to 64
; clocks after the end bit, unverified), K29.13 (8 clocks after a token,
; unverified).

        .equ CLK_HZ, 60000000
        .equ H, CLK_HZ / 500000          ; cycles per CLK phase
        .equ P, (H >= 8) * (H - 6) + (H < 8) * 2   ; timer period: phase = P + 6
        .equ CLK, 21                     ; uo5
        .equ CMD, 4                      ; uio4
        .equ NINIT, 80                   ; power-up clocks (>= 74, K29.8)
        .equ NTAIL, 10                   ; clocks after a token (>= 8, K29.13)
        .equ NWAIT, 65                   ; rising edges to look for a start bit

; registers: r0 first inbox byte (kind), r1-r3 command bits / response,
; r4 CRC, r5 scratch, r6 = P (never changed), r7 counter

start:  set     CMD                      ; output register 1 while still an input
        ldw     r6, P
        sett    r6
        ldi     r7, NINIT
        call    clocks

; ---- next command (clock stopped, low) --------------------------------
main:   ldi     r4, 0                    ; CRC7 << 1
        pop     r0
        mov     r5, r0
        andi    r5, 0x3F
        ori     r5, 0x40                 ; start 0, transmission 1, index
        mov     r1, r5
        swap    r1
        call    crcb
        pop     r5                       ; argument 31:24
        or      r1, r5
        call    crcb
        pop     r5                       ; 23:16
        mov     r2, r5
        swap    r2
        call    crcb
        pop     r5                       ; 15:8
        or      r2, r5
        call    crcb
        pop     r5                       ; 7:0
        mov     r3, r5
        swap    r3
        call    crcb
        ori     r4, 1                    ; end bit
        or      r3, r4                   ; r1:r2:r3 = the 48 command bits

; ---- send the command -------------------------------------------------
        sett    r6                       ; restart the tick grid
        oen     CMD                      ; drives the 1 already written: no edge
        ldi     r7, 48
txl:    shl     r3
        rcl     r2
        rcl     r1                       ; C = next bit
        wrc     CMD                      ; CLK is low
        waitd   1
        set     CLK                      ; the card samples the bit
        sett    r6
        waitd   1
        clr     CLK
        sett    r6
        djnz    r7, txl
        oef     CMD                      ; release after the falling edge past the end bit
        cmpi    r0, 0x40
        bcs     tail                     ; kind 0: no response

; ---- look for the response's start bit --------------------------------
        ldi     r7, NWAIT
srch:   waitd   1
        set     CLK
        sett    r6
        bp0     CMD, found               ; CMD as at this rising edge
        waitd   1
        clr     CLK
        sett    r6
        djnz    r7, srch
        ldi     r5, 0xFF                 ; no start bit by the 65th edge
        push    r5
        sett    r6                       ; the push may have waited
        bra     tail

found:  ldi     r1, 0                    ; the start bit, 0
        ldi     r3, 8
        ldi     r2, 6                    ; kind 1: 48 bits
        cmpi    r0, 0x80
        bcs     rxin
        ldi     r2, 17                   ; kind 2: 136 bits
        bra     rxin
rxl:    waitd   1
        set     CLK
        sett    r6
        rdc     CMD                      ; C = CMD as at this rising edge
        rcl     r1
rxin:   djnz    r3, rxlo
        waitd   1
        clr     CLK
        push    r1                       ; a byte, MSB first
        sett    r6                       ; the push may have waited
        ldi     r3, 8
        djnz    r2, rxl
        bra     tail
rxlo:   waitd   1
        clr     CLK
        sett    r6
        bra     rxl

; ---- clocks with CMD high after a token, then the next command ---------
tail:   ldi     r7, NTAIL
        call    clocks
        jmp     main

; r7 clocks, CMD untouched; enters and leaves with CLK low
clocks: waitd   1
        set     CLK
        sett    r6
        waitd   1
        clr     CLK
        sett    r6
        djnz    r7, clocks
        ret

; r4 = CRC7 << 1 updated with the byte in r5 (K29.3, x^7 + x^3 + 1, MSB first)
crcb:   xor     r4, r5
        ldi     r7, 8
crcl:   shl     r4
        cmpi    r4, 0xFF                 ; C = 1: bit 8 clear
        bcs     crcn
        xori    r4, 0x12
crcn:   andi    r4, 0xFF
        djnz    r7, crcl
        ret
