; l3bus.s: a Philips L3-bus device, the control port of a UDA1341TS (task R2-24)
;
; What it does
;   Takes address commands (L3MODE low, 8 clocks, bit 0 first). Its device
;   address is 000101 (KR24.5), so it answers to three address bytes:
;     0x14 DATA0, 0x16 STATUS: every whole data byte written goes to the host;
;     0x15 DATA1: every data window reads one peak level value out:
;                 0, PL0 .. PL5, 0 on clocks 1 to 8 (KR24.10).
;   The selection holds over halts until the next address command; any other
;   address (0x17 too) deselects. A byte cut by L3MODE after 1 to 7 bits is
;   dropped (KR24.4, KR24.11).
;
; Pins (KR24.1)
;   L3MODE ui3 (in), L3CLOCK ui4 (in), L3DATA uio4 (in with pull-up; push-pull
;   while a value is read out, KR24.19). No other pin is touched.
;
; Host interface (thread 0; start it at word 0; thread 1 is not used)
;   Inbox : peak level values, 0 to 63, one byte each. One is taken at the
;           first clock of each read-out; with the inbox empty the read-out
;           gives 0 (KR24.20).
;   Outbox: two bytes for each stored byte: address byte (0x14 or 0x16), data.
;
; Timing (worst cases in core cycles, pad to pad, any phase of the bus against
; the thread's slots; a slot is 2 cycles, the synchroniser 2)
;   L3CLOCK fall to a read-out bit (or to the driver on): 5 to 8. Allowed: 180 ns,
;       10 at 60 MHz, 9 at 50 MHz.
;   L3MODE fall to L3DATA released: 5 to 6. Allowed: 190 ns, 11 and 9.
;   L3DATA is sampled in the slot before the one that first sees L3CLOCK high:
;       at most one cycle after the edge, at most 2 before it (the source gives 30 ns
;       after, 190 ns before; KR24.12 to KR24.18). Reading data after a WTR
;       would be too late.
;   The program follows the edges of the bus and has no timer, so no number
;   here is computed from CLK_HZ.
;
; Limits
;   Clock 50 MHz or more for the bus at its minima (2 Mbit/s, 190 ns gaps).
;   The host must keep room in the outbox (16 bytes, 8 stored bytes): when it
;   is full the firmware waits and may miss bus traffic.
;   One tile, under 256 words, so any tile.
;
; Facts: TASK.md KR24.1, KR24.3 to KR24.20.

.equ CLK_HZ, 60000000
.assert CLK_HZ >= 50000000, "l3bus needs a clock of 50 MHz or more"

.equ MODE, ui3
.equ CLK,  ui4
.equ DAT,  uio4

.equ DATA0,  0x14
.equ DATA1,  0x15
.equ NOTB1,  0xFD               ; DATA0 and STATUS (0x16) differ in bit 1 only

; r0 shift register   r5 bit count   r6 selection: 0x14, 0x15, 0x16, 0 = none

        wt1   MODE              ; the synchroniser shows 0 for two cycles
        ldi   r6, 0

; ---- L3MODE high: a data window (or idle), by selection. L3CLOCK is high,
;      r5 = 8 if something is selected
high:   cmpi  r6, DATA1
        beq   rd
        cmpi  r6, 0
        bne   wr

; ---- not selected: only an L3MODE fall matters
none:   ldi   r6, 0
        wt0   MODE

; ---- L3MODE is (or is about to be) low: a halt if it rises with no clock,
;      an address command if L3CLOCK falls first
low:    ldi   r5, 8
low_w:  bp1   MODE, high
        bp1   CLK, low_w
        ldi   r0, 0             ; so that r0 is the byte alone after the swap
ad:     bp1   CLK, ad
ad_s:   rdc   DAT
        bp0   CLK, ad_s
        rcr   r0
        djnz  r5, ad
        swap  r0
        mov   r6, r0
        cmpi  r6, DATA1
        beq   rd
        andi  r0, NOTB1
        cmpi  r0, DATA0
        bne   none
        ldi   r5, 8             ; DATA0 or STATUS. L3MODE may still be low: then
                                ; wr goes to low, and high brings it back

; ---- written byte, L3MODE high. L3CLOCK is high at wr.
wr:     bp0   MODE, low         ; halt or address command: bits so far dropped
        bp1   CLK, wr
wr_s:   rdc   DAT               ; the last sample before L3CLOCK is seen high
        bp0   CLK, wr_s
        rcr   r0
        djnz  r5, wr
        swap  r0                ; whole byte: store it
        push  r6
        push  r0
        bra   low

; ---- read-out. The driver goes on at the first clock fall, not before, so a
;      transfer without data never drives. uio_out of DAT is 0 here (clock 1).
rd:     bp0   MODE, low
        bp1   CLK, rd
        oen   DAT
        ldi   r0, 0
        popnb r0                ; r0 stays 0 if the inbox is empty
        andi  r0, 0x3F          ; clock 8 is 0
        ldi   r5, 7
rd_n:   shr   r0                ; C = the next bit
rd_h:   bp0   CLK, rd_h
rd_l:   bp0   MODE, rd_z        ; (a cut read-out: let go)
        bp1   CLK, rd_l
        wrc   DAT
        djnz  r5, rd_n
        wt0   MODE              ; bit 8 stays until L3MODE falls
rd_z:   oef   DAT
        clr   DAT
        bra   low
