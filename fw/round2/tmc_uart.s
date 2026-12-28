; tmc_uart.s: the UART side of a TMC2209 stepper driver (Trinamic single wire)
;
; Keyer is the slave. It measures the bit time of every datagram on the sync
; nibble, checks the CRC, passes writes to its host, answers reads and counts
; writes. Thread 0 does everything; thread 1 is never started.
;
; Pins
;   uio4       PDN_UART, the wire: input, driven push-pull only for a reply
;   ui3, ui4   slave address bit 0 and bit 1, constant
;   uo2-uo4    used as memory: SENDDELAY bits 1 to 3 (bit 0 changes nothing)
;   uo5        1 = the datagram began too soon after an error: lost whole
;   uo6        1 = the datagram is for another slave
;   uo7        1 = byte 1 is 0xFF or close to it: another slave's reply, 8 bytes
;
; Host interface
;   start thread 0 at word 0 (after a reset: SENDDELAY and the pins are 0)
;   outbox 0   a write to this slave: byte 2 as received, then data, 4 bytes in
;              wire order. A read of this slave: byte 2 as received (bit 7 = 0)
;   inbox 0    four data bytes, in wire order, for each answered read of a
;              register other than 0x02 (IFCNT)
;
; Datagram handling (fact ids of TASK.md)
;   characters 8N1, LSB first (KR11.1, 2); bit time from the 4 bits between the
;   falling edge of the start bit and that of bit 3 (KR11.5), 9000 to 500000
;   baud (KR11.6); reply at that rate (KR11.20); formats KR11.3, 4, 18, 20;
;   CRC KR11.12, 16; SENDDELAY KR11.11; driver off 4 bit times after the last
;   stop bit (KR11.15); IFCNT KR11.17; other addresses KR11.19; address KR11.22.
;   Errors (KR11.7 to 10): a wrong CRC, 63 bit times between start bits, a low
;   pulse below 1.33 us. After one, a datagram that begins before the line was
;   high for 12 bit times (of the last correct datagram) is followed to its end
;   and dropped, and the 12 bit times start again.
;
; Limits: CLK_HZ from 45 MHz; the host must keep room in the outbox (a full
; one stops the receiver) and the inbox filled for reads.
;
; A read request to address 0xFF and the start of another slave's reply look
; alike: 4 bytes are taken as a request if their CRC is right and the line then
; stays high for 11.5 bit times, else the datagram has 8 bytes.
;
; Registers
;   r0 r1  the four data bytes (r0 = first << 8 | second); scratch
;   r2     byte 2 of the datagram      r3  CRC, bit-reversed (LSB first)
;   r4     bit time of this datagram   r5  bit time of the last correct one
;   r6     IFCNT (low 8 bits)          r7  the byte; scratch

.equ CLK_HZ, 60000000
.assert CLK_HZ >= 45000000, "tmc_uart: 500000 baud needs CLK_HZ >= 45 MHz"
.assert CLK_HZ <= 120000000, "tmc_uart: 9000 baud needs CLK_HZ <= 120 MHz"

.equ WIRE,  4
.equ ADR0,  11
.equ ADR1,  12
.equ SDLY1, 18
.equ SDLY2, 19
.equ SDLY3, 20
.equ MUTE,  21
.equ OTHER, 22
.equ LONG,  23

.equ GLITCH, CLK_HZ / 750000    ; 16 cycles of 12 MHz = 1.333 us
.equ TSLOW,  CLK_HZ / 9000      ; the slowest bit time, until one is measured
.equ PAUSE,  54                 ; + 8.5 bits since the start bit = 62.5 and more
.equ IDLE,   12

        ldw   r5, TSLOW
        ldi   r6, 0
        set   WIRE              ; the level to drive once the driver is on
        bra   ready

; ---- errors: wait for 12 bit times of high line; a start bit before that
;      opens a datagram that is followed and dropped
err:    set   MUTE
        wt1   WIRE
        sett  r5
        setd  IDLE
        wtft  WIRE
        bcc   first
ready:  clr   MUTE
        wtf   WIRE

; ---- first character: glitch filter and bit time
first:  rdcyc r0                ; the falling edge of the start bit
        sett  r5
        setd  60
        wt1t  WIRE
        bcs   err
        rdcyc r7
        sub   r7, r0            ; r7 = width of the low pulse
        cmpi  r7, GLITCH
        bcs   err
        wtft  WIRE              ; bit 1 (2 bit times)
        bcs   err
        wtft  WIRE              ; bit 3 (4 bit times)
        rdcyc r4
        bcs   err
        sub   r4, r0
        addi  r4, 2
        shr   r4
        shr   r4                ; r4 = bit time
        mov   r1, r4
        shr   r1                ; r1 = half
        mov   r2, r1
        shr   r2                ; r2 = quarter
        sub   r7, r4            ; the start bit must be one bit time +- 1/4
        add   r7, r2
        cmp   r7, r1
        bcc   err
        addi  r1, -38           ; cycles since the edge
        sett  r1
        waitd 1
        sett  r4                ; middle of bit 3
        ldw   r7, 0x5008        ; bits 0 to 3 are 1 0 1 0; marker for 4 more
        ldi   r3, 0x6C          ; the CRC after them
        call  bits

; ---- byte 1: the address
        call  getb
        inr   r1, ADR1
        shl   r1
        inr   r0, ADR0
        or    r1, r0
        clr   OTHER
        cmp   r1, r7
        beq   mine
        set   OTHER
mine:   clr   LONG              ; five ones or more: 0xFF, also with up to
        ldi   r1, 0             ; three wrong bits, so a reply's length
        ldi   r0, 8
ones:   shr   r7
        bcc   zero
        inc   r1
zero:   djnz  r0, ones
        cmpi  r1, 5
        bcs   byte2
        set   LONG

; ---- byte 2: the register, and with it the length
byte2:  call  getb
        mov   r2, r7
        cmpi  r7, 0x80
        bcc   data              ; a write
        rdc   LONG
        bcc   last              ; a read request
        mov   r0, r3            ; another slave's reply, 8 bytes; but if the
        call  getb              ; CRC is right already and the line stays
        rev8  r0                ; high, it was a read request to 0xFF
        cmp   r0, r7
        bne   data1
        setd  IDLE + 1
        wtft  WIRE
        bcs   whole
        call  getb2
        bra   data2
whole:  mov   r5, r4
        bra   again

data:   call  getb
data1:  mov   r0, r7
        swap  r0
        call  getb
data2:  or    r0, r7
        call  getb
        mov   r1, r7
        swap  r1
        call  getb
        or    r1, r7

; ---- the CRC byte
last:   swap  r3
        or    r2, r3            ; keep the CRC in r2[15:8]
        call  getb
        rev8  r7
        swap  r7
        xor   r2, r7            ; r2[15:8] = 0 if it is right
        mov   r7, r2
        ldih  r7, 0
        cmp   r7, r2
        bne   bad
good:   rdc   MUTE
        bcc   take
bad:    jmp   err
take:   mov   r5, r4            ; the last correct datagram's bit time
        rdc   OTHER
        bcs   again
        push  r2
        cmpi  r2, 0x80
        bcs   read

; ---- a write to this slave
        inc   r6
        swap  r0
        push  r0
        swap  r0
        push  r0
        swap  r1
        push  r1
        cmpi  r2, 0x83
        bne   d3
        mov   r7, r1            ; SLAVECONF: SENDDELAY = data bits 11..8
        shr   r7
        outr  SDLY1, r7
        shr   r7
        outr  SDLY2, r7
        shr   r7
        outr  SDLY3, r7
d3:     swap  r1
        push  r1
again:  jmp   ready

; ---- a read of this slave: the deadline is 8.5 bit times into the CRC byte
read:   waitd 3                 ; timing: the push above waits for the host only if the outbox is full
        oen   WIRE              ; 1.5 bit times after the stop bit
        mov   r7, r4            ; move the grid by half a bit
        shr   r7
        addi  r7, -14
        sett  r7
        waitd 1
        sett  r4                ; 2 bit times after the stop bit
        waitd 5
        bp0   SDLY1, s2
        waitd 16
s2:     bp0   SDLY2, s4
        waitd 32
s4:     bp0   SDLY3, s8
        waitd 64
s8:     ldi   r3, 0
        ldi   r7, 0x05
        call  send
        ldi   r7, 0xFF
        call  send
        mov   r7, r2
        call  send
        ldi   r0, 4
rdat:   cmpi  r2, 2
        beq   ifcnt
        pop   r7
        bra   rsend
ifcnt:  ldi   r7, 0             ; IFCNT: 0, 0, 0, count
        cmpi  r0, 1
        bne   rsend
        mov   r7, r6
rsend:  call  send
        djnz  r0, rdat
        mov   r7, r3
        rev8  r7
        call  send
        waitd 5                 ; the stop bit and four more
        oef   WIRE
        jmp   ready

; ---- receive one character, r7 = byte. Leaves the deadline in the middle of
;      its bit 7; never returns after an error
getb:   sett  r5
        setd  PAUSE
        wtft  WIRE
        bcs   gerr
getb2:  mov   r7, r4
        shr   r7
        addi  r7, -16           ; cycles since the edge
        sett  r7
        waitd 1
        sett  r4                ; middle of the start bit
        delay 8
        rdc   WIRE              ; high: a pulse, not a start bit
        bcs   gerr
        ldi   r7, 0x80          ; marker for 8 bits
bits:   waitd 1
        rdc   WIRE
        bcc   b0
        xori  r3, 1
b0:     shr   r3
        bcc   b1
        xori  r3, 0xE0
b1:     rdc   WIRE
        rcr   r7
        bcc   bits
        swap  r7
        ret
gerr:   jmp   err

; ---- send r7 as one character, first edge one bit time after the deadline;
;      returns with the stop bit on the line
send:   waitd 1                 ; timing: a pop before it waits only if the host has not queued the data
        clr   WIRE
        ldih  r7, 1             ; the stop bit
s1:     waitd 1
        shr   r7
        wrc   WIRE
        beq   sent
        bcc   c0
        xori  r3, 1
c0:     shr   r3
        bcc   s1
        xori  r3, 0xE0
        bra   s1
sent:   ret
