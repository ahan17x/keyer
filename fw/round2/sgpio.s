; sgpio.s: the target (backplane side) of an SGPIO bus, SFF-8485 Rev 0.7.
;
; What it does. Latches SLoad and SDataOut at each falling edge of SClock,
; finds the bit streams (a latched SLoad of 1 straight after five or more
; latched 0s ends one and starts the next), shows bits 0 to 11 on twelve
; indicator pins, reports every drive and every stream end to the host, and
; answers on SDataIn from the host's records. SClock, SLoad and SDataOut all
; at 1 for 65 to 66 ms: indicators off, SDataIn released, 0xC0 reported, back
; to the state at power on.
;
; Pins
;   ui3 SClock, ui4 SLoad, ui5 SDataOut   inputs
;   uio4 SDataIn                          open drain, 1 = released
;   uo2 to uo7       OD0.0 OD0.1 OD0.2 OD1.0 OD1.1 OD1.2   push-pull, 1 = on
;   uio0 to uio3     OD2.0 OD2.1 OD2.2 OD3.0               push-pull, 1 = on
;   uio5, uio6       OD3.1 OD3.2                           push-pull, 1 = on
;   uio7             not used, stays an input
;
; Host interface. Start thread 0 at address 0; thread 1 is not used.
;   Inbox 0, one record per stream: a byte per drive (bits 2:0 = IDn.2 to
;     IDn.0), then 0x80. A drive's byte is taken after the falling edge before
;     the drive's first bit; the bits past the record are 1. A stream begins,
;     and takes its record, with the start before its bit 0.
;   Outbox 0: a byte per drive (bits 2:0 = ODn.2 to ODn.0, bits not sent are
;     0), then 0x80 | bits mod 3 << 4 | L3..L0 at the stream's end; 0xC0 when
;     the initiator went away.
;
; Limits. SClock up to 100 kHz (high 4.4 us, low 4.7 us at least) with a core
; clock of 20 MHz or more; streams of any length from 6 bits; CLK_HZ up to
; 65.5 MHz (one timer tick is 1 ms). POP and PUSH block: a record must be there
; when its stream starts and the host must keep the outbox from filling.
;
; TASK.md facts relied on: KR27.3, 4 (open drain), 5 to 9 (clock and data
; timing), 10 to 13 (SDataIn timing, latching edge, change at the rising edge),
; 14 to 16 (start rule, L0 to L3), 19 (length), 20 (64 ms), 21, 23, 24, 28, 29
; (bit order and levels), 25 (four drives), 26 (uneven clock), 27 (restart).

.equ CLK_HZ, 60000000
.equ MS, CLK_HZ / 1000          ; one timer tick: 1 ms
.equ IDLE, 66                   ; ticks: 65 to 66 ms after the last low level
.assert MS <= 65535, "CLK_HZ above 65.5 MHz: the 1 ms tick does not fit"
.assert CLK_HZ >= 20000000, "CLK_HZ below 20 MHz: too slow for 100 kHz"

.equ SCLK,  ui3
.equ SLOAD, ui4
.equ SDO,   ui5
.equ SDI,   uio4

; r0 scratch
; r1 the last 16 latched SLoad bits, newest in bit 15 (all 1 = no 0s yet)
; r2 the current drive's OD bits
; r3 mask of the next OD bit in r2: 1, 2, 4 (1 outside a stream)
; r4 ID bits still to send, next in bit 0
; r5 L3..L0 of the stream
; r6 bit number in the stream, stops at 12
; r7 0 no stream, 1 stream with its record used up to 0x80, 2 record open

        od    SDI               ; released
        ldi   r0, 0x6F
        outoe r0                ; uio indicators: outputs, 0
        ldw   r0, MS
        sett  r0
        call  fresh
        bra   high

; ---- SClock is high: wait for its falling edge, watch the 64 ms
high:   setd  IDLE              ; some line was low just now
watch:  bp0   SCLK, fall
        bp0   SLOAD, high
        bp0   SDO, high
        bdr   gone
        bra   watch

gone:   clr   uo2               ; the initiator went away
        clr   uo3
        clr   uo4
        clr   uo5
        clr   uo6
        clr   uo7
        clr   uio0
        clr   uio1
        clr   uio2
        clr   uio3
        clr   uio5
        clr   uio6
        set   SDI
        ldi   r0, 0xC0
        push  r0
        call  flush             ; the rest of a stream's record
        call  fresh
rest:   bp0   SCLK, fall        ; no second 0xC0 until a line was low
        bp0   SLOAD, high
        bp0   SDO, high
        bra   rest

; ---- falling edge: latch the bit (SLoad and SDataOut hold for 4.4 us)
fall:   rdc   SLOAD
        rcr   r1
        cmpi  r7, 0
        beq   latched           ; no stream yet: only look for a start
        rdc   SDO
        bcc   zero
        or    r2, r3
zero:   cmpi  r6, 12
        bhs   shown             ; no indicator for this bit
        mov   r0, r6
        inc   r6
        shl   r0
        addi  r0, show
        rdc   SDO
        jmpr  r0
show:   wrc   uo2
        bra   shown
        wrc   uo3
        bra   shown
        wrc   uo4
        bra   shown
        wrc   uo5
        bra   shown
        wrc   uo6
        bra   shown
        wrc   uo7
        bra   shown
        wrc   uio0
        bra   shown
        wrc   uio1
        bra   shown
        wrc   uio2
        bra   shown
        wrc   uio3
        bra   shown
        wrc   uio5
        bra   shown
        wrc   uio6
        bra   shown
shown:  cmpi  r6, 4             ; bit 3 just latched: r1[15:12] = L3..L0
        bne   drive
        mov   r5, r1
        swap  r5
        andi  r5, 0xF0
        shr   r5
        shr   r5
        shr   r5
        shr   r5
drive:  shl   r3
        cmpi  r3, 8
        bne   latched
        push  r2                ; a whole drive
        ldi   r2, 0
        ldi   r3, 1

latched:
        mov   r0, r1            ; 1 now and 0 the five times before?
        swap  r0
        andi  r0, 0xFC
        cmpi  r0, 0x80
        bne   answer

; ---- a start: end the stream that runs, begin the next
        cmpi  r7, 0
        beq   begin
        cmpi  r3, 1
        beq   whole
        push  r2                ; the drive the stream ended in
whole:  mov   r0, r3            ; 1, 2, 4 -> bits mod 3 = 0, 1, 2
        shr   r0
        shl   r0
        shl   r0
        shl   r0
        shl   r0
        or    r0, r5
        ori   r0, 0x80
        push  r0
        call  flush             ; its 0x80, if not taken yet
begin:  ldi   r2, 0
        ldi   r3, 1
        ldi   r6, 0
        ldi   r7, 2

; ---- the ID bit of the next clock, put out at the rising edge
answer: cmpi  r3, 1
        bne   next              ; inside a drive
        cmpi  r7, 2
        bne   ones
        pop   r4
        cmpi  r4, 0x80
        blo   next              ; a drive's byte
        ldi   r7, 1             ; 0x80: the record is used up
ones:   ldi   r4, 0xFF
next:   shr   r4
        wt1   SCLK
        wrc   SDI
        bra   high

; ---- drop the inbox up to 0x80 if the stream's record is still open
flush:  cmpi  r7, 2
        bne   done
drop:   pop   r0
        cmpi  r0, 0x80
        blo   drop
done:   ret

; ---- the state at power on: no stream, no 0s counted
fresh:  ldw   r1, 0xFFFF
        ldi   r2, 0
        ldi   r3, 1
        ldi   r7, 0
        ret
