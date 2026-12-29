; uni_o.s: a UNI/O serial EEPROM slave (Microchip 11XX, device address 0xA0)
; on the one-wire bus SCIO. Line code, clock recovery, MAK/SAK, the commands,
; the STATUS register and the write cycle are here; the array is the host's.
;
; Pin     uio4 = SCIO, push-pull while Keyer sends its own bits, released (OE
;         off) all other time. External pull-up.
;
; Host    Thread 0 only, started at word 0. Thread 1 is started by thread 0.
;   inbox 0   array bytes for READ and CRRD, in the order they are sent. One
;             byte is taken per byte sent, just before it is sent.
;   outbox 0  pairs: 01 cc  command code cc acknowledged
;                    02 bb  address, data or WRSR byte bb acknowledged
;                    04 ss  acknowledge after a NoMAK, ss = STATUS then
;                           (ss bit 0 = 1 after a WRITE: commit it)
;
; Commands: 03 READ, 06 CRRD, 6C WRITE, 05 RDSR, 6E WRSR, 96 WREN, 91 WRDI,
; 6D ERAL, 67 SETAL. Anything else, a MAK/NoMAK in the wrong place, a bit with
; no middle edge or a refusal in a write cycle: NoSAK, then the line is ignored
; until a standby pulse.
;
; How it works
;   Header   Cycles from the rise of bit 0 to the fall of the MAK = 8 UI; / 16
;            is the half bit r0. The timer ticks once per half bit.
;   Per byte The middle edge of every MAK/NoMAK restarts the timer, and the
;            time since the last one / 20 is the next half bit, so phase and
;            period both follow the master.
;   Bits in  The level 1/4 UI before and after the middle of each bit; equal
;            levels are a missing edge.
;   Standby  360 to 380 us of high, counted from at most 1.3 UI after the rise
;            (a real one is 600 us, other highs are at most 200 us).
;   WIP      is "thread 1 runs": it waits 1.6 ms and halts.
;
; Limits  CLK_HZ 50 or 60 MHz, 10 to 100 kbit/s with 5 % drift and 0.06 UI of
;         jitter. (10 UI must be below 65536 cycles: at 60 MHz, 9.2 kbit/s.)
;         An outbox left full, or an empty inbox in a READ, delays the SAK.
;
; TASK.md facts used: KR30.1 to .5 line code, .6 .7 .13 header, .8 .9 .17 to
; .19 modes, .10 to .12 MAK and SAK, .14 to .28 commands and STATUS, .29 write
; time, .31 to .36 tolerances and pin, .37 .38 (unverified there) the four
; writes with WEL = 0 and WEL in a write cycle (cleared at its start here).
;
; Registers, thread 0: r0 half bit in cycles, r1 byte, r2 CYC at the last MAK
; edge, r3 STATUS (WEL, BP), r4 0 = MAK, 1 = NoMAK after a byte, r5 scratch,
; r6 cycles between the last two MAK edges, r7 what follows a SAK: 0 receive a
; byte, 1 send r1, 2 nothing.

        .equ CLK_HZ, 60000000
        .equ P, 4                       ; SCIO
        .equ TICK, CLK_HZ / 50000       ; 20 us
        .equ LAG, 12                    ; cycles from a MAK edge to our own edge, taken off

        .assert CLK_HZ >= 45000000, "uni_o: CLK_HZ too low for 100 kbit/s"
        .assert CLK_HZ <= 61000000, "uni_o: 10 UI at 10 kbit/s does not fit in 16 bits"

        rds   r4
        andi  r4, 0x40                  ; which thread
        bne   wcyc
        ldi   r3, 0
        wt0   P                         ; power-up: a low first, then a standby pulse

; Idle: ignore everything until SCIO has been high for 360 to 380 us.
idle:   ldw   r4, TICK
        sett  r4
isb:    wt1   P
        setd  19
        wt0t  P
        bcc   isb

; Armed: a low pulse and a header. A long high in it (300 us after a fall) is a
; standby pulse: start over.
arm:    ldw   r4, TICK
        sett  r4
ahi:    wt0   P
        wt1   P                         ; bit 0 starts
        rdcyc r2
        ldi   r6, 5
hfall:  setd  15
        wtft  P
        bcs   ahi
        djnz  r6, hfall
        rdcyc r0                        ; the fall that starts the MAK
        sub   r0, r2
        addi  r0, 8
        shr   r0
        shr   r0
        shr   r0
        shr   r0                        ; the half bit, rounded
        wt1   P                         ; middle of the MAK
        sett  r0
        rdcyc r2
        ldi   r7, 0
        waitd 1
        call  xhdr                      ; one bit with nobody driving, then the address
        cmpi  r1, 0xA0
        bne   idle
        tst   r4, r4
        bne   done
        call  xrx                       ; the command code

        cmpi  r1, 0x05
        beq   rdsr
        cmpi  r1, 0x96
        beq   wren
        cmpi  r1, 0x91
        beq   wrdi
        rds   r5
        andi  r5, 0x20                  ; the others are refused in a write cycle
        bne   idle
        cmpi  r1, 0x03
        beq   read
        cmpi  r1, 0x06
        beq   crrd
        cmpi  r1, 0x6C
        beq   write
        cmpi  r1, 0x6E
        beq   wrsr
        cmpi  r1, 0x6D
        beq   eral
        cmpi  r1, 0x67
        beq   eral
nosak:  bra   idle

; Thread 1: the write cycle, 80 ticks of 20 us, once per START.
wcyc:   ldw   r0, TICK
        sett  r0
        waitd 80
        halt
        bra   wcyc

; Checks and reports. No return if the MAK/NoMAK is the wrong one.
nomak1: tst   r4, r4                    ; code, NoMAK wanted
        beq   nosak
        bra   rep1
mak1:   tst   r4, r4                    ; code, MAK wanted
        bne   nosak
rep1:   ldi   r5, 1
rep:    push  r5
        push  r1
        ret
mak2:   tst   r4, r4                    ; address byte, MAK wanted
        bne   nosak
rep2:   ldi   r5, 2
        bra   rep

stat:   mov   r1, r3                    ; r1 = STATUS now
        rds   r5
        andi  r5, 0x20
        beq   stat1
        inc   r1
stat1:  ret

rdsr:   call  mak1
rdsrl:  call  stat
        call  xtx
        tst   r4, r4
        beq   rdsrl
        bra   done

wren:   call  nomak1
        ori   r3, 0x02
        bra   done
wrdi:   call  nomak1
        andi  r3, 0x0C
        bra   done

read:   call  mak1
        call  xrx
        call  mak2
        call  xrx
        call  mak2
        bra   rdata
crrd:   call  mak1
rdata:  pop   r1
        call  xtx
        tst   r4, r4
        beq   rdata
        bra   done

wrsr:   call  mak1
        call  xrx
        tst   r4, r4
        beq   nosak
        call  rep2
        mov   r5, r3
        andi  r5, 0x02
        beq   done
        mov   r3, r1                    ; the new BP
        bra   wstart

write:  call  mak1
        call  xrx
        call  mak2
        call  xrx
        call  mak2
wdata:  call  xrx
        call  rep2
        tst   r4, r4
        beq   wdata
        bra   commit

eral:   call  nomak1
commit: mov   r5, r3
        andi  r5, 0x02
        beq   done                      ; WEL = 0: acknowledged, nothing starts
wstart: andi  r3, 0x0C                  ; WEL off
        start                           ; WIP on

done:   call  stat                      ; a NoMAK in the right place: report, SAK, armed
        ldi   r5, 4
        call  rep
        ldi   r7, 2
        bra   xsak

; One SAK, then a byte in (xrx) or r1 out (xtx), then the master's MAK/NoMAK.
; Entered in the second half of a MAK/NoMAK; returns just after the middle edge
; of the next one, with the timer started there. A missing edge ends in idle.
xrx:    ldi   r7, 0
        bra   xsak
xtx:    ldi   r7, 1
xsak:   rev8  r1
        not   r1                        ; bit 0 = the first half of the first bit
        clr   P
        waitd 1                         ; timing: PUSH and POP before it wait only for a host slower than TASK.md allows
        oen   P                         ; SAK, low half
        sett  r0
        addi  r6, 10                    ; r0 = r6 / 20, rounded
        ldw   r5, 20 << 11
        ldi   r4, 12
        ldi   r0, 0
        not   r0
xdiv:   cmp   r6, r5
        bcs   xdiv1
        sub   r6, r5                    ; C = 0
xdiv1:  rcl   r0                        ; quotient bits, inverted
        shr   r5
        djnz  r4, xdiv
        not   r0

xhdr:   ldi   r6, 8
        cmpi  r7, 1
        waitd 1
        set   P                         ; SAK, high half
        sett  r0                        ; the new half bit from here on
        waitd 1                         ; the end of the SAK
        bne   xrel
xbit:   outr  P, r1                     ; first half: the bit inverted
        not   r1
        waitd 1
        outr  P, r1                     ; second half: the bit
        shr   r1
        not   r1
        waitd 1
        djnz  r6, xbit
xrel:   oef   P
        cmpi  r7, 2
        beq   over                      ; the command is over
        mov   r5, r0
        shr   r5
        sett  r5                        ; from bit boundaries to 1/4 and 3/4 of the bits
        waitd 1
        sett  r0
        cmpi  r7, 1
        beq   xmak
        ldi   r1, 0
rbit:   inr   r4, P
        waitd 1
        inr   r5, P
        xor   r4, r5
        beq   nosak2                    ; no middle edge
        shr   r5
        rcl   r1
        waitd 1
        djnz  r6, rbit

xmak:   mov   r5, r0
        addi  r5, -LAG
        setd  1                         ; the edge comes before 3/4 of the bit
        inr   r4, P                     ; r4 = 1: high first, a NoMAK
        beq   xmak1
        wt0t  P
xmak0:  sett  r5                        ; first tick: the SAK begins
        rdcyc r6
        bcs   nosak2                    ; no MAK and no NoMAK
        mov   r5, r6
        sub   r6, r2
        mov   r2, r5
        ret
xmak1:  wt1t  P
        bra   xmak0
nosak2: jmp   idle
over:   jmp   arm
