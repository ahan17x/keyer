; fm_floppy.s: the controller of an FM diskette (IBM 3740 format, ECMA-54), R2-36.
;
; What it does. Thread 0 takes a command from its inbox, finds the named sector
; in the drive's raw read pulses, checks its identifier (marks by their missing
; clocks, EDC), and then reads the Data Block to the outbox or writes a new one.
; Thread 1 is not used.
;
; Pins (all active high)
;   ui3 (11) READ DATA  in   a pulse a flux transition, the rising edge counts
;   ui4 (12) INDEX      in   one pulse a revolution
;   uo5 (21) WRITE DATA out  a pulse a flux transition, the rising edge counts
;   uo6 (22) WRITE GATE out  1 while writing
;
; Host interface (thread 0's inbox and outbox)
;   READ   01 T S               -> mark (FB or F8), 128 data bytes, 00 or 01 (EDC wrong)
;   WRITE  02 T S M n d1 .. dn  -> 00 when WRITE GATE has fallen; the rest is 00
;   both                        -> 10 at the third rising edge of INDEX (not found);
;                                  a WRITE's M, n and data are taken all the same
;   Another first byte is dropped. M, n and the data stay in the inbox until the
;   identifier is found, so the host may still be sending them during the search.
;
; How it reads. Every spacing of two rising edges is short (up to 2.50 us) or long
; (from 3.10 us); the timer's period is the border, 2.80 us. The last 16 spacings
; are a shift register, 1 = long: FE*, FB* and F8* after a run of 00 are ten long
; (zeros), three short, three long (data to data, the clock between left out).
; With every clock present the number of shorts between two longs is even, so no
; data can look like that; ten longs keep a write splice from it. From the mark
; on a long is a 0, two shorts are a 1. The EDC runs over every bit from the mark
; on and is 0 at the end.
;
; How it writes. The timer is restarted at the end of the identifier's last EDC
; cell with a period of half a cell: 175 periods to WRITE GATE, one more to the
; first pulse (352 us and under 2 us of latency), and a place a period from there
; on, 2 * 8 a byte, clock bits FF or C7. Two bytes FF end the block.
;
; Limits. CLK_HZ a multiple of 1 MHz (an even period), 30 MHz and up. n is at most
; 128. The outbox must be read during a READ (a byte every 32 us) and the inbox
; filled during a WRITE (likewise). No READ DATA edge for about 280 us restarts the
; search, so INDEX is counted on a silent track too; a Data Block that breaks off
; like that after its mark gets no status.
;
; TASK.md facts: KR36.1, .3, .7, .9 to .12, .14 to .34 as they stand in its text.

        .equ CLK_HZ, 60000000
        .equ RD,   11                   ; READ DATA
        .equ IDX,  12                   ; INDEX
        .equ WD,   21                   ; WRITE DATA
        .equ WG,   22                   ; WRITE GATE

        .equ HALF, CLK_HZ / 500000      ; half a bit cell, 2 us
        .equ TLIM, CLK_HZ / 10000 * 28 / 1000   ; border of short and long, 2.8 us
        .equ QUIET, 100                 ; borders without an edge before the search restarts
        .assert CLK_HZ % 1000000 == 0, "CLK_HZ must be a multiple of 1 MHz"
        .assert CLK_HZ >= 30000000, "CLK_HZ must be at least 30 MHz"
        .assert CLK_HZ <= 60000000, "above 60 MHz the pulse width is not checked"

; Registers, searching and reading      writing
;   r0  scratch                         the mark M
;   r1  bits read, a 1 ahead of them    the byte (sent from bit 15)
;   r2  EDC                             EDC
;   r3  spacings / address / count      byte count
;   r4  bit 15 WRITE, T, S              data bytes still to come from the host
;   r5  INDEX phase                     clock bits (sent from bit 15)
;   r6  EDC polynomial                  EDC polynomial
;   r7  TLIM                            bit count

; ---------------------------------------------------------------- commands
cmd:    pop   r3
        inr   r5, IDX                   ; INDEX phase: even = low, odd = high; a
        neg   r5                        ; level that is 1 already starts at -1
        cmpi  r3, 1
        beq   take
        cmpi  r3, 2
        bne   cmd                       ; not a command
take:   pop   r4
        swap  r4
        pop   r0
        or    r4, r0
        shr   r3                        ; 1 -> 0, 2 -> 1
        beq   isrd
        ldw   r0, 0x8000
        or    r4, r0
isrd:   ldw   r6, 0x1021
        ldw   r7, TLIM

; ---------------------------------------------------------------- find the identifier
search: call  mark
        cmpi  r1, 0xFE
        bne   search
ident:  call  rd16                      ; T 00
        mov   r3, r1
        call  rd16                      ; S 00
        swap  r1
        or    r3, r1
        call  rd16                      ; EDC
        cmpi  r2, 0
        bne   search
        mov   r0, r4                    ; the wanted T and S without the WRITE bit
        shl   r0
        shr   r0
        cmp   r0, r3
        bne   search
        mov   r0, r4
        shl   r0                        ; C = WRITE
        bcs   write

; ---------------------------------------------------------------- read
rdmark: call  mark
        cmpi  r1, 0xFE
        beq   ident                     ; no Data Block: go on with this identifier
        cmpi  r1, 0xFB
        beq   rddata
        cmpi  r1, 0xF8
        bne   rdmark
rddata: push  r1
        ldi   r3, 128
rdnext: call  rd8
        push  r1
        djnz  r3, rdnext
        call  rd16                      ; EDC
        ldi   r0, 0
        cmpi  r2, 0
        beq   reply
        ldi   r0, 1
reply:  push  r0
        bra   cmd

; ---------------------------------------------------------------- not found
nofind: ldi   r0, 0x10
        push  r0
        shl   r4
        bcc   cmd
        pop   r0                        ; a WRITE's M, n and data
        pop   r0
        cmpi  r0, 0
        beq   cmd
drain:  pop   r1
        djnz  r0, drain
        bra   cmd

; ---------------------------------------------------------------- mark: wait for a mark
; Returns r1 = the mark (F8 to FF), r2 = the EDC over it, at the clock edge that
; starts the next byte. Leaves to nofind at the third rising edge of INDEX.
dead:   jmp   search                    ; from anywhere below: no edge for long
mark:   ldi   r3, 0
        sett  r7
        setd  QUIET
mkloop: inr   r0, IDX
        xor   r0, r5
        shr   r0                        ; C = INDEX changed
        bcc   mksame
        inc   r5
mksame: cmpi  r5, 5                     ; up, down, up, down, up
        beq   nofind
        wtrt  RD
        bcs   dead
        rdt   r0                        ; borders passed, less QUIET
        sett  r7
        setd  QUIET
        addi  r0, QUIET - 1             ; C = 1: long
        rcl   r3
        mov   r0, r3
        addi  r0, 0x39                  ; 0xFFC7: ten long, three short, three long
        bne   mkloop
        wtrt  RD                        ; from the fifth bit's data to the sixth's clock
        bcs   dead
        sett  r7
        setd  QUIET
        ldw   r2, 0xFFE0                ; EDC over five ones from FFFF
        ldw   r1, 0x201F                ; the five ones, and three bits to come
        bra   bits

; rd16, rd8: read 16 or 8 bits into r1, first bit highest, and the EDC r2
rd16:   ldi   r1, 1
        bra   bits
rd8:    ldw   r1, 0x0100
bits:   wtrt  RD
        bcs   dead
        rdt   r0
        sett  r7
        setd  QUIET
        addi  r0, QUIET - 1
        bcs   zero
        wtrt  RD                        ; that was data; the next clock
        bcs   dead
        sett  r7
        setd  QUIET
        shl   r2
        bcs   one1
        xor   r2, r6
one1:   setc
        rcl   r1
        bcc   bits
        ret
zero:   shl   r2
        bcc   zero1
        xor   r2, r6
zero1:  shl   r1
        bcc   bits
        ret

; ---------------------------------------------------------------- write
write:  ldw   r0, HALF
        sett  r0                        ; the grid of the whole block starts here
        pop   r0                        ; M
        pop   r4                        ; n
        ldi   r3, 6
        waitd 175                       ; timing: M and n are in the inbox or 64 cycles a byte away
        set   WG
wzero:  ldi   r1, 0
        call  wbyte
        djnz  r3, wzero
        ldw   r2, 0xFFFF
        mov   r1, r0
        ldw   r5, 0xC7FF
        call  wclk
        ldi   r3, 128
wdata:  ldi   r1, 0
        cmpi  r4, 0
        beq   wfill
        pop   r1
        dec   r4
wfill:  call  wbyte
        djnz  r3, wdata
        ldi   r3, 2
wedc:   mov   r1, r2                    ; the high byte; sending it moves the low one up
        swap  r1
        andi  r1, 0xFF
        call  wbyte
        djnz  r3, wedc
        ldi   r3, 2
wtail:  ldi   r1, 0xFF
        call  wbyte
        djnz  r3, wtail
        clr   WG
        ldi   r0, 0
        bra   reply

; wbyte: send the byte r1 with all clocks; wclk: with the clocks r5[15:8]
wbyte:  ldw   r5, 0xFFFF
wclk:   swap  r1
        xor   r2, r1
        ldi   r7, 8
wbit:   shl   r5
        waitd 1                         ; timing: the host fills the inbox, 64 cycles a byte
        wrc   WD                        ; clock place
        shl   r2
        bcc   wnox
        xor   r2, r6
wnox:   delay 4
        clr   WD                        ; 8 or 9 slots wide
        shl   r1
        waitd 1
        wrc   WD                        ; data place
        delay 6
        clr   WD                        ; 8 slots wide
        djnz  r7, wbit
        ret
