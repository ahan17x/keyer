; irig_b.s: IRIG-B time code generator and reader (format B004: pulse width
; code on a logic level, BCD time of year, BCD year, control functions, SBS).
;
; Thread 0 is the generator, thread 1 the reader; they share the program and
; nothing else. The host starts thread 0 at word 0; thread 0 starts thread 1.
;
; Pins   uo5 TX    the generated code, high = pulse, low until the first P0
;        ui3 RX    the code to read, low when idle
;        uo6 LOCK  high while the reader is in step
;
; Host   inbox 0   12-byte record (the setting): seconds, minutes, hours, day of
;                  year tens/units, day hundreds, year (all BCD), CF 1-8, 9-16,
;                  17-18, SBS 0-7, 8-15, 16. The first P0 starts 2 ms after the
;                  last byte, Pr 10 ms later, then one frame a second.
;                  Later, at most once a frame and 100 to 600 ms after its Pr:
;                  3 bytes, new CF bits, used from the next frame on.
;        outbox 1  one such record for every good frame read, during its P0.
;        outbox 0 and inbox 1 are not used.
;
; Limits CLK_HZ 100 kHz to 65.5 MHz (1 ms is one timer period of 16 bits; at
;        100 kHz the update at a year's end nearly fills the 2 ms after P0).
;        The setting's SBS must fit its time (its bit 16 is worked out from the
;        hour). Years 2000 to 2099, no leap seconds, no run past year 99.
;        The reader takes pulses by count, not by time: the level 3.0 to 3.5 ms
;        after a leading edge tells 0 from 1, at 6.0 to 6.5 ms it tells a marker.
;
; Facts  KR5.1 (P0 Pr pair), KR5.2 (10 ms), KR5.3 (formats), KR5.4 (2, 5 ms),
;        KR5.5 (8 ms), KR5.6 to KR5.8 (words, index markers, unused words),
;        KR5.9 KR5.10 (counting), KR5.11 (CF), KR5.12 (edge jitter),
;        KR5.13 (worked frame), KR5.14 (high is the pulse), KR5.15 (one-way)

.equ CLK_HZ, 60000000
.equ MS,     CLK_HZ / 1000        ; thread 0's tick, 1 ms
.equ HALF,   CLK_HZ / 2000        ; thread 1's tick, 0.5 ms
.assert MS <= 65535, "CLK_HZ too high: 1 ms does not fit the timer"
.assert MS >= 100, "CLK_HZ below 100 kHz: too few slots in 2 ms"

.equ TX,   uo5
.equ LOCK, uo6
.equ RX,   ui3

        start                   ; (thread 1 does it too: no effect)
        rds   r7
        andi  r7, 0x40          ; thread id
        beq   gener
        jmp   reader

; ---------------------------------------------------------------- generator
; r0 min:sec   r1 year:hour   r2 day of year, BCD   r4 SBS bits 15..0
; r3, r5 the two CF decades as sent, 1 above their 9 bits   r6, r7 scratch

gener:  pop   r0                ; seconds
        pop   r7                ; minutes
        swap  r7
        or    r0, r7
        pop   r1                ; hours
        pop   r2                ; day, tens and units
        pop   r7                ; day, hundreds
        swap  r7
        or    r2, r7
        pop   r7                ; year
        swap  r7
        or    r1, r7
        call  cfload
        pop   r4                ; SBS
        pop   r7
        swap  r7
        or    r4, r7
        pop   r7                ; SBS bit 16: follows from the hour
        ldw   r7, MS
        sett  r7
        ldi   r6, 1
        call  send              ; the first P0

frame:  ldi   r6, 1
        call  send              ; Pr
        mov   r6, r0
        ldih  r6, 1             ; 8 pulses, not 9, to P1
        call  bcd8
        mov   r6, r0
        swap  r6
        call  bcd               ; minutes
        mov   r6, r1
        call  bcd               ; hours
        mov   r6, r2
        call  bcd               ; day, units and tens
        mov   r6, r2
        swap  r6
        call  bcd               ; day, hundreds
        mov   r6, r1
        swap  r6
        call  bcd               ; year
        mov   r6, r3
        call  send              ; CF 1 to 9
        mov   r6, r5
        call  send              ; CF 10 to 18
        bfe   sbs
        call  cfload            ; new CF bits came: from the next frame on
sbs:    mov   r6, r4
        mov   r7, r4
        swap  r7
        shr   r7                ; C = bit 8, r7 = bits 9 to 15 and rubbish
        ldih  r6, 2
        bcc   sb1
        ldih  r6, 3
sb1:    call  send              ; SBS 0 to 8
        mov   r6, r7
        andi  r6, 0x7F
        ldih  r6, 2
        mov   r7, r1            ; bit 16 is 1 from 18:12:16 on: hour >= 18 and
        andi  r7, 0xFF          ; the low 16 bits have wrapped
        cmpi  r7, 0x18
        bcs   sb2
        mov   r7, r4
        shl   r7
        bcs   sb2
        ori   r6, 0x80
sb2:    inc   r4
        call  send              ; SBS 9 to 16, index marker, P0

        ; one second on, in the 2 ms after P0
        mov   r6, r0
        call  binc
        mov   r0, r6
        cmpi  r7, 0x60
        bne   frame
        swap  r6
        andi  r6, 0xFF
        call  binc
        swap  r6
        mov   r0, r6            ; minutes, seconds 0
        cmpi  r7, 0x60
        bne   frame
        ldi   r0, 0
        mov   r6, r1
        call  binc
        mov   r1, r6
        cmpi  r7, 0x24
        bne   frame
        ldi   r4, 0             ; midnight
        swap  r1
        andi  r1, 0xFF          ; r1 = year
        mov   r6, r2
        call  binc
        cmpi  r7, 0xA0
        bne   up1
        addi  r6, 0x60          ; carry into the hundreds
up1:    mov   r2, r6
        ldw   r7, 0x366         ; first day that is not in the year
        mov   r6, r1
        andi  r6, 0x13          ; 10 t + u is divisible by 4: u even, and
        beq   leap              ; u bit 1 = t bit 0
        cmpi  r6, 0x12
        bne   up2
leap:   inc   r7
up2:    cmp   r2, r7
        bne   up3
        ldi   r2, 1
        mov   r6, r1
        call  binc
        mov   r1, r6
up3:    swap  r1                ; hour 0
        bra   frame

; r6 low byte + 1 in BCD, no carry out of the byte; r7 = that byte
binc:   inc   r6
        mov   r7, r6
        andi  r7, 0x0F
        cmpi  r7, 0x0A
        bne   bi1
        addi  r6, 6
bi1:    mov   r7, r6
        andi  r7, 0xFF
        ret

; three bytes of CF bits -> r3 = 1, CF 9..1   r5 = 1, CF 18..10
cfload: pop   r3
        pop   r5
        pop   r7
        ldih  r3, 2
        shr   r5
        bcc   cf1
        ldih  r3, 3
cf1:    ori   r7, 4
        swap  r7
        shr   r7
        or    r5, r7
        ret

; send the BCD byte in r6: units, index marker, tens, marker
bcd:    ldih  r6, 2
bcd8:   mov   r7, r6
        andi  r7, 0xF0
        add   r6, r7
; send r6 from bit 0 up; its highest 1 is sent as the marker that ends it.
; Returns at the marker's trailing edge, 2 ms before the next pulse is due.
send:   shr   r6                ; C = bit; Z = 1: the marker (and C = 1)
        waitd 2                 ; timing: pops only after bfe saw the CF bytes, all three are in the inbox
        set   TX
        waitd 2
        wrc   TX
        waitd 3
        beq   se1
        clr   TX
se1:    waitd 3
        clr   TX
        bne   send
        ret

; ---------------------------------------------------------------- reader
; r0 min:sec   r1 day:hour   r2 year:hundreds   r3 CF 16..1   r5 CF 18,17
; r4 SBS   r6 the decade being read   r7 markers still wanted for a pair + 1

reader: ldw   r7, HALF
        sett  r7

hunt:   clr   LOCK              ; a pulse that is no marker, out of step
        ldi   r7, 2
next:   wtr   RX
        setd  0
        waitd 13
        bp0   RX, hunt
pair:   djnz  r7, next
                                ; two markers in a row: the last was count 0
        ldi   r6, 0
        ldih  r6, 1             ; 8 pulses, not 9, to P1
        call  dec8
        shr   r6                ; the ninth bit of the others: 0
        call  tobcd
        mov   r0, r6            ; seconds
        call  rbcd
        swap  r6
        or    r0, r6            ; minutes
        call  rbcd
        mov   r1, r6            ; hours
        call  rbcd
        swap  r6
        or    r1, r6            ; day, units and tens
        call  rbcd
        mov   r2, r6            ; day, hundreds
        call  rbcd
        swap  r6
        or    r2, r6            ; year
        call  dec
        mov   r4, r6
        call  dec
        call  join
        mov   r3, r4            ; CF
        mov   r5, r7
        call  dec
        mov   r4, r6
        call  dec
        call  join              ; SBS
        push  r0                ; a good frame, now in its P0
        swap  r0
        push  r0
        push  r1
        swap  r1
        push  r1
        push  r2
        swap  r2
        push  r2
        push  r3
        swap  r3
        push  r3
        push  r5
        push  r4
        swap  r4
        push  r4
        andi  r7, 1             ; not count 98, an index marker
        push  r7
        set   LOCK
        ldi   r7, 1             ; the next pulse must be Pr
        bra   next

; two decades r4, r6 (9 bits each, from bit 6 up) -> r4 = bits 0 to 15,
; r7 = bits 16, 17
join:   ldi   r7, 0
        shl   r6
        shl   r6
        rcl   r7
        shl   r6
        rcl   r7
        shl   r4
        swap  r4
        shl   r4                ; C = bit 0
        adc   r4, r6
        ret

; read a BCD decade -> r6 = the byte
rbcd:   rdlr  r5
        call  dec
        bra   to1
tobcd:  rdlr  r5
to1:    shl   r6                ; from units in bits 9:6, tens in 14:11
        swap  r6                ; tens in 7:4, units in 2:0 and 15
        mov   r7, r6
        andi  r7, 0xF0
        shl   r6
        andi  r6, 0x0E
        adc   r6, r7
        jmpr  r5

; read pulses up to the marker that ends the decade -> r6 = 9 bits from bit 6
; up. A 1 ahead of the data reaches bit 0 when the marker is due.
dec:    ldi   r6, 0
        ldih  r6, 2
dec8:   ldi   r7, 1             ; the pulse before was a marker
pulse:  wtr   RX
        setd  0
        waitd 7
        rdc   RX                ; 1 or marker
        waitd 6
        bp1   RX, mark
        ldi   r7, 2
        rcr   r6
        bcc   pulse
        bra   hunt              ; no marker where one is due
mark:   shr   r6
        bcs   good
        clr   LOCK              ; a marker where none is due: perhaps it is P0,
        bra   pair              ; or Pr when the pulse before was a marker
good:   ret
