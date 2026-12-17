; qi.s - Qi power receiver (PRx) to power transmitter data packets, thread 0.
;
; What it does. For each packet the host hands in, sends on the modulator
; pin: a preamble of PRE (16) ONEs, the header byte, the message bytes and
; the checksum byte (header XOR every message byte), each byte as 11 bits
; (start ZERO, 8 data bits LSB first, odd parity, stop ONE), coded as
; differential bi-phase at 2 kbit/s: a transition at the start of every bit,
; and a second one at the centre of a ONE. The line is low before the first
; preamble edge (so that edge is off to on). The packet ends at the centre
; edge of the last stop bit; exactly one half-bit (250 us) later the
; modulator is switched off (an edge after an odd number of bytes, a no-op
; write after an even number). Then the checksum is pushed to the outbox.
;
; Pins. uo5 (pin 21): modulator, 1 = on, 0 = off; 0 at reset and idle. It is
; never written before the first preamble. No other pin is used.
;
; Host interface (thread 0). Inbox: the header byte, then the message bytes,
; as many as the header gives (K35.6); no length, no checksum. Message bytes
; are popped one at a time, each in the half-bit after the previous byte's
; stop-bit centre, so the host must keep the inbox filled (messages up to 27
; bytes). Outbox: one byte per packet, the checksum, pushed after the line
; is low. Timing: the preamble's first edge comes one half-bit (250 us) after
; the header is popped; the header is not popped before 27 half-bits after
; the previous packet's end edge, so the next packet starts 28 half-bits
; (7 ms) after that end at the earliest, or 250 us after a later header.
;
; Timing. The timer ticks once per half-bit, HALF = CLK_HZ / 4000 cycles
; (15000 at 60 MHz, 12500 at 50 MHz, 250 at 1 MHz), restarted by SETT when
; each header is popped. Every edge is a pin write in the slot right after a
; WAITD 1, so all edges of a packet sit on the half-bit grid with the same
; offset. The longest path between two WAITDs is the byte change-over
; (about 45 slots), so CLK_HZ must be at least about 400 kHz.
;
; Limits. Messages of 1 to 27 bytes (all of K35.6). If a message byte is not
; in the inbox when it is needed, POP waits and the packet's timing breaks
; (the host must keep it filled). If the outbox is full, PUSH waits for the
; host, delaying the next packet.
;
; Facts relied on (TASK.md): K35.1 (500 us a bit), K35.2 (differential
; bi-phase), K35.3 (11-bit byte, odd parity), K35.4 (preamble 11 to 25 ONEs,
; no pauses), K35.6 (message size from header), K35.7 (checksum), K35.8
; (end edge, off edge, line low between packets), K35.9 (tsilent >= 6 ms,
; target 7 ms), K35.14 (off edge 250 us after the end edge), K35.15 (no quiet
; time over 625 us inside a packet).
;
; Registers: r0 = 0 (for ADC), r1 = line level (0/1), r2 = bits to send
; (LSB first), r3 = bit counter, r4 = byte, r5 = checksum, r6 = bytes left
; after the current one, r7 = scratch.

        .equ CLK_HZ, 60000000
        .equ HALF, CLK_HZ / 4000        ; cycles per half-bit (K35.1)
        .equ PRE, 16                    ; preamble ONEs (K35.4: 11 to 25)
        .equ GAP, 26                    ; half-bits after the off edge before the next header pop (K35.9)
        .equ MOD, 21                    ; uo5, the modulator

        .assert HALF <= 65535, "CLK_HZ too high: half-bit period does not fit the timer"
        .assert HALF >= 100, "CLK_HZ too low: byte change-over does not fit a half-bit"
        .assert PRE <= 16, "preamble is sent from one 16-bit register"

reset:
        ldi   r0, 0
        ldi   r1, 0                     ; line is low (uo5 = 0 at reset); not written here

packet:
        pop   r4                        ; header (waits for the host)
        ldw   r7, HALF
        sett  r7                        ; half-bit grid: first tick HALF cycles from here
        mov   r5, r4                    ; checksum starts as the header (K35.7)
        ; message size (K35.6) into r6
        mov   r6, r4
        cmpi  r4, 0x20
        bcs   sz1
        cmpi  r4, 0x80
        bcs   sz2
        cmpi  r4, 0xE0
        bcs   sz3
        shr   r6                        ; 0xE0-0xFF: 20 + (h - 224) / 4 = h / 4 - 36
        shr   r6
        addi  r6, -36
        bra   szok
sz3:    shr   r6                        ; 0x80-0xDF: 8 + (h - 128) / 8 = h / 8 - 8
        shr   r6
        shr   r6
        addi  r6, -8
        bra   szok
sz2:    shr   r6                        ; 0x20-0x7F: 2 + (h - 32) / 16 = h / 16
        shr   r6
        shr   r6
        shr   r6
        bra   szok
sz1:    ldi   r6, 1                     ; 0x00-0x1F: 1
szok:   inc   r6                        ; bytes after the header: message + checksum
        ; preamble: PRE ONEs (K35.4)
        ldw   r2, 0xFFFF
        ldi   r3, PRE
        call  bits

        ; prepare and send the byte in r4 (we are in the half-bit after a centre edge)
prep:   mov   r2, r4
        ldi   r7, 0
        ldi   r3, 8
par:    shr   r2                        ; count the ONEs of the data byte
        adc   r7, r0
        djnz  r3, par
        xori  r7, 1                     ; odd parity: ONE when the count is even (K35.3)
        andi  r7, 1
        ori   r7, 2                     ; stop bit ONE above the parity bit
        swap  r7                        ; stop at bit 9, parity at bit 8
        or    r7, r4                    ; data at bits 7:0
        mov   r2, r7
        xori  r1, 1                     ; start bit (ZERO): a transition at its start only
        waitd 1                         ; timing: the POP of the next message byte before it; the host keeps the inbox filled
        outr  MOD, r1
        ldi   r3, 10
        waitd 1                         ; centre of the start bit: no transition
        call  bits                      ; data, parity, stop

        ; half-bit after the stop bit's centre edge
        dec   r6
        bcs   done                      ; that was the checksum: packet ended
        beq   cksum
        pop   r4                        ; next message byte (the host keeps the inbox filled)
        xor   r5, r4
        bra   prep
cksum:  mov   r4, r5
        bra   prep

done:   ldi   r1, 0
        waitd 1
        outr  MOD, r1                   ; modulator off 250 us after the end edge (K35.8, K35.14)
        push  r5                        ; checksum to the host, line already low
        waitd GAP                       ; timing: PUSH waits only if the host left the outbox full
        jmp   packet                    ; next header popped 27 half-bits after the end edge

        ; send r3 bits of r2, LSB first, differential bi-phase (K35.2)
bits:   xori  r1, 1
        waitd 1
        outr  MOD, r1                   ; transition at the start of every bit
        shr   r2                        ; C = the bit
        adc   r1, r0                    ; a ONE toggles the line at the centre
        andi  r1, 1
        waitd 1
        outr  MOD, r1                   ; centre (a write of the same level for a ZERO)
        djnz  r3, bits
        ret
