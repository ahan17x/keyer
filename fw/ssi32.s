; ssi32.s: Keyer as the SPI master of a Bosch SSI32 slave (TASK T2-44).
;
; What it does. Thread 0 takes SSI32 messages from its inbox and sends each
; one in its own CS#-low window on SPI mode 0 (SCK idles low, both sides
; sample on the rising edge, data changes while SCK is low), 8-bit words,
; MSB first, 100 kHz (KT44.8, KT44.10, KT44.12). In the same transfer it
; reads the slave's message on MISO and pushes every received byte to the
; outbox.
;   CTRL (first byte bit 7 = 0, KT44.2): 64 bytes in the window: CTRL, LUN,
;     SIZE, CRC, SIZE data bytes, then 0x00 padding to 64 (KT44.4, KT44.5).
;   ACK (first byte bit 7 = 1, KT44.3): 4 bytes: the ACK byte and three 0x00.
;   The CRC byte is the host's, sent unchanged (KT44.9). One message per
;   window (KT44.6).
;
; Pins. SCK = uo5 (pin 21), MOSI = uo6 (pin 22), CS# = uo7 (pin 23),
;   MISO = ui3 (pin 11, input).
;
; Host interface. Thread 0 inbox: messages back to back. A byte with bit 7
;   = 1 is a whole ACK message (1 inbox byte). Otherwise CTRL, LUN, SIZE, CRC
;   and SIZE data bytes (4 + SIZE inbox bytes); the firmware pads to 64. A
;   message starts once its first byte is in the inbox; later bytes are
;   popped one byte ahead of the wire (the host keeps the inbox topped up).
;   Outbox: every byte received on MISO, in order (64 per CTRL window, 4 per
;   ACK window), pushed with PUSHNB: a byte that finds the outbox full is
;   dropped, the transfer never waits for the host.
;
; Timing. Timer period H = CLK_HZ / 200000 cycles (300 at 60 MHz, 250 at
;   50 MHz, 40 at 8 MHz); every SCK and CS# edge is one slot after a WAITD.
;   SCK high H, low H inside a byte, low 2H between bytes; first SCK rise H
;   after CS# falls; CS# rises H after the last SCK fall; CS# high at least
;   2H before every fall. MOSI changes two slots after an SCK fall (or after
;   CS# falls). MISO is read three slots after each SCK rise.
;   At reset CS# is low (uo7 = 0): the first instruction raises it, and SCK
;   makes no edge before that.
;
; Limits. SIZE must be 0 to 60 (KT44.5); a larger SIZE is not checked and
;   would leave its extra data bytes in the inbox. If the inbox runs dry in
;   the middle of a message, the POP blocks with SCK low and the byte gap
;   stretches (the host must keep it topped up, as TASK.md states). Clocks
;   below 5.6 MHz are refused (.assert: the byte work needs H >= 28).
;
; Facts relied on (TASK.md): KT44.1, KT44.2, KT44.3, KT44.4, KT44.5, KT44.6,
;   KT44.7, KT44.8, KT44.9 (unverified), KT44.10 (unverified), KT44.11,
;   KT44.12.

        .equ CLK_HZ, 60000000
        .equ H, CLK_HZ / 200000         ; half SCK period in cycles (100 kHz)
        .assert H >= 28, "ssi32: CLK_HZ too low for the byte work (needs H >= 28)"
        .assert H <= 65535, "ssi32: H does not fit the timer"

        .equ SCK, uo5
        .equ MOSI, uo6
        .equ CSN, uo7
        .equ MISO, ui3

; r0 tx shift register, r1 rx shift register, r2 bit count, r3 bytes left in
; the window (this one included), r4 inbox bytes still to pop for this
; message, r6 = H.

start:
        set   CSN               ; rule 1: CS# up first (reset left it low)
        ldw   r6, H
        sett  r6
        waitd 2                 ; CS# high 2H before the first fall

msg:
        pop   r0                ; first byte of the next message (CS# high)
        sett  r6                ; restart the timer: anchor for the window
        ldi   r3, 4             ; ACK: 4 bytes on the wire
        ldi   r4, 0             ;      nothing more from the inbox
        cmpi  r0, 0x80
        bhs   isack
        ldi   r3, 64            ; CTRL: 64 bytes on the wire
        ldi   r4, 3             ;       LUN, SIZE, CRC (+ SIZE data later)
isack:
        swap  r0                ; tx byte into bits 15:8
        ldi   r2, 8
        waitd 1
        clr   CSN               ; CS# falls (SCK is low)

bit:
        shl   r0                ; C = next bit, MSB first
        wrc   MOSI              ; MOSI changes while SCK is low
        waitd 1
        set   SCK               ; rising edge: both sides sample
        delay 1
        rdc   MISO              ; MISO, stable since the last fall
        rcl   r1
        waitd 1
        clr   SCK               ; falling edge: slave shifts its next bit
        djnz  r2, bit

        ; byte done: SCK is low, the gap to the next rise is 2H
        pushnb r1               ; received byte; dropped if the outbox is full
        dec   r3
        beq   endmsg
        ldi   r0, 0             ; padding unless the inbox has more of it
        cmpi  r4, 0
        beq   gap
        pop   r0                ; next byte (the host keeps the inbox topped up)
        dec   r4
        cmpi  r3, 62            ; the byte just popped is SIZE (CTRL only)
        bne   gap
        add   r4, r0            ; SIZE data bytes follow the CRC
gap:
        waitd 1                 ; timing: the host keeps the inbox topped up, so the pop does not wait
        swap  r0
        ldi   r2, 8
        bra   bit

endmsg:
        waitd 1                 ; H after the last SCK fall
        set   CSN               ; CS# rises: end of the window
        waitd 2                 ; CS# high at least 2H before the next fall
        bra   msg
