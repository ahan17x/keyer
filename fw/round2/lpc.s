; lpc.s: Keyer as the host of an LPC bus (Intel LPC Interface Specification
; 1.1), and the source of its clock and reset. One thread (T0) does it all.
;
; What it does. Holds LRESET# low for about 120 us with LCLK running, gives 8
; more clocks, then for ever: collects one whole command from the inbox, runs
; its bus cycle, and answers in the outbox. Between cycles LCLK is stopped low.
;
; Pins
;   uio4..uio7  LAD[0..3]   push-pull, driven only in the host's fields
;   uo5         LCLK        made by SET / CLR: high for 1 to 2 slots
;   uo6, uo7    LFRAME#, LRESET#
;   uio0..uio3 are never driven (their output bits do change behind OE = 0).
;
; Host interface (inbox / outbox of T0)
;   00 AH AL             I/O read         02 AH AL D            I/O write
;   04 A3 A2 A1 A0       memory read      06 A3 A2 A1 A0 D      memory write
;   Di B1 B2 B3 B4       firmware read    Ei B1 B2 B3 B4 D0..   firmware write
;     i = IDSEL, B1..B4 = 7 address nibbles then MSIZE; N = 1 << MSIZE bytes
;   Answer: 00 (READY) or 0A (ERROR), then for a read its N bytes, lowest
;   address first; or FF alone if the cycle was aborted. The first byte goes
;   out as soon as SYNC ends, the data as it arrives.
;
; Limits
;   LCLK is a software clock: a period is 4 to 22 slots (8 to 44 core cycles)
;   as long as the outbox has room. A read of more than 15 bytes whose outbox
;   is not emptied stretches LCLK's low phase until there is room.
;   CLK_HZ 44 to 90 MHz (the longest period under 1000 ns, high over 11 ns).
;   Firmware writes of 1, 2 or 4 bytes; serial IRQ, DMA and bus master cycles
;   are not made. Sync 1001 is treated as a reserved value.
;
; TASK.md facts used: KR17.1 .3 .4 .32 (clock), .5 .6 .7 .9 (edges), .11 .12
; .13 (reset), .14 to .24 (cycles), .20 .25 .26 .29 .30 .31 (SYNC), .27 .28
; .39 (abort), .36 (pull-ups).
;
; Invariant: LCLK is low between the pieces below, and LAD or LFRAME# change
; only while it is low, so never in the first cycle of its high phase.
;
; Registers: r5[7:0] command, r5[15:8] nibbles to write (0 = a read);
; r1, r2 address words; r3 bytes to read, or r3, r4 the data to write as
; nibbles in bus order; r0, r6, r7 scratch.

.equ CLK_HZ, 60000000
.assert CLK_HZ >= 44000000, "lpc: an LCLK period would exceed 1000 ns"
.assert CLK_HZ <= 90000000, "lpc: LCLK high would be too short"

.equ LCLK,   uo5
.equ LFRAME, uo6
.equ LRESET, uo7

.equ RSTCLKS, CLK_HZ * 6 / 1000000 + 1  ; clocks of 20 cycles in 120 us

; ---------------------------------------------------------------- reset
        clr   LRESET
        clr   LCLK
        ldi   r0, 0
        outoe r0                ; LAD floats
        set   LFRAME
        ldw   r1, RSTCLKS
rst:    set   LCLK              ; 10 slots a clock
        clr   LCLK
        delay 6
        djnz  r1, rst
        set   LRESET
        ldi   r1, 8             ; at least 5 clocks before the first START
idle:   nop
        set   LCLK
        clr   LCLK
        djnz  r1, idle

; ------------------------------------------------- collect one command
main:   pop   r5                ; r5[15:8] = 0
        ldi   r3, 1             ; N
        call  getw
        mov   r1, r7
        mov   r0, r5
        andi  r0, 0xFC
        beq   iomem             ; 00, 02: a 16-bit address
        call  getw
        mov   r2, r7
        mov   r0, r5
        andi  r0, 0x80
        beq   iomem
        andi  r7, 0x0F          ; MSIZE
        beq   fwdir
size:   shl   r3                ; N = 1 << MSIZE
        djnz  r7, size
fwdir:  mov   r0, r5
        andi  r0, 0x20          ; 1110 write, 1101 read
        bra   dir
iomem:  mov   r0, r5
        andi  r0, 0x02
dir:    beq   go
        mov   r6, r3
        call  getd
        mov   r3, r7
        swap  r3
        cmpi  r6, 1
        beq   count
        call  getd
        or    r3, r7
        cmpi  r6, 2
        beq   count
        call  getd
        mov   r4, r7
        swap  r4
        call  getd
        or    r4, r7
count:  shl   r6                ; 2N nibbles
        swap  r6
        or    r5, r6

; ------------------------------------- START, type or IDSEL, address
go:     clr   LFRAME
        outb  r5                ; the START nibble is the command's high one
        ldi   r0, 0xF0
        outoe r0
        mov   r7, r5
        swap  r7
        ldi   r6, 1
        call  send
        set   LFRAME
        ldi   r6, 1
        call  send              ; type or IDSEL: the command's low nibble
        mov   r7, r1
        ldi   r6, 4
        call  send
        mov   r0, r5
        andi  r0, 0xFC
        beq   data
        mov   r7, r2
        ldi   r6, 4
        call  send
data:   mov   r6, r5
        swap  r6
        andi  r6, 0xFF
        beq   tar               ; a read
        mov   r7, r3
        cmpi  r6, 8
        bne   last
        ldi   r6, 4
        call  send
        mov   r7, r4
        ldi   r6, 4
last:   call  send
        ldi   r3, 0             ; nothing to read

; ----------------------------------------------------------- TAR, SYNC
tar:    ldi   r0, 0xF0
        outb  r0                ; first clock: 1111 driven
        set   LCLK
        clr   LCLK
        ldi   r0, 0
        outoe r0                ; second clock: let go
        ldi   r6, 9             ; the 9th short wait aborts
        set   LCLK
        clr   LCLK
        nop
sync0:  ldi   r7, 3             ; the 3rd undefined value in a row aborts
sync:   nop
        inb   r0                ; the peripheral's value, late in the clock
        set   LCLK              ; the edge that ends this SYNC clock
        andi  r0, 0xF0
        clr   LCLK
        beq   ready
        cmpi  r0, 0xA0
        beq   error
        cmpi  r0, 0x60
        beq   sync0             ; long wait: no limit
        cmpi  r0, 0x50
        beq   short
        djnz  r7, sync          ; undefined
        bra   abort
short:  djnz  r6, sync0

; --------------------------------------------------------------- abort
abort:  clr   LFRAME            ; LCLK is low, the deciding edge is past
        ldi   r1, 0xF0
        outb  r1
        nop
        set   LCLK              ; first edge with LFRAME# low
        clr   LCLK
        nop
        outoe r1                ; the peripheral let go; drive 1111
        ldi   r6, 3
ablp:   nop
        set   LCLK              ; edges 2, 3, 4
        clr   LCLK
        djnz  r6, ablp
        nop
        set   LFRAME
        nop
        nop
        set   LCLK              ; one clock with LFRAME# high
        clr   LCLK
        ldi   r0, 0xFF
        push  r0
        jmp   main              ; LAD stays parked at 1111

; ------------------------------------------- end of SYNC, data, TAR
error:  ldi   r0, 0x0A
ready:  push  r0                ; 00 or 0A
        mov   r3, r3
        beq   tail              ; a write
byte:   inb   r7                ; low nibble
        set   LCLK
        clr   LCLK
        andi  r7, 0xF0
        shr   r7
        shr   r7
        shr   r7
        shr   r7
        inb   r0                ; high nibble
        set   LCLK
        clr   LCLK
        andi  r0, 0xF0
        or    r0, r7
        push  r0
        djnz  r3, byte
tail:   nop
        set   LCLK              ; the peripheral's 1111
        clr   LCLK
        nop
        nop
        set   LCLK              ; floating
        clr   LCLK
        jmp   main

; --------------------------------------------------------- subroutines
; send: r6 nibbles of r7, bits 15:12 first, one a clock
send:   mov   r0, r7
        swap  r0
        outb  r0                ; bits 15:12 on LAD
        set   LCLK
        shl   r7
        clr   LCLK
        shl   r7
        shl   r7
        shl   r7
        djnz  r6, send
        ret

; getw: r7 = the next two inbox bytes, first one high
getw:   pop   r7
        swap  r7
        pop   r0
        or    r7, r0
        ret

; getd: r7 = the next inbox byte with its nibbles exchanged
getd:   pop   r7
        mov   r0, r7
        swap  r0
        or    r7, r0            ; H L H L
        shl   r7
        shl   r7
        shl   r7
        shl   r7                ; L H L 0
        swap  r7
        andi  r7, 0xFF
        ret
