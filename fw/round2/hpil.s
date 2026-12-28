; hpil.s: an HP-IL loop device (talker, listener, service request)
;
; One device in a Hewlett-Packard Interface Loop: T1,2,3,4 L1 SR1 AA1 PD0;
; C0 RL0 PP0 DC0 DT0 DD0 (KR20.50). Every frame is taken in whole, then
; repeated, changed, replaced or absorbed (KR20.25).
;
; Pins
;   ui3  (11) in   line high        uo5 (21) out  line high
;   ui4  (12) in   line low         uo6 (22) out  line low
;   uio0-7, uo2-4, uo7: the mailbox from thread 1 to thread 0 (driven by the
;   chip, nothing to be connected): uio = D7..D0, uo2 = C0 (S), uo3 = C1 (E),
;   uo4 = C2, uo7 = 1 while it holds a frame that is not taken yet. Thread 0
;   changes uo2-4 to the class of the frame it sends.
;
; Host interface (thread 0 is started at 0 and starts thread 1)
;   inbox 0:  records of two bytes, kind then value. 0: data byte, 1: end byte
;             (E = 1), 2: status byte (bit 6 = rsv, 0x00 at reset, KR20.42).
;             One data record is read ahead, a status record behind it is seen
;             only when that data byte has been sent.
;   outbox 0: two bytes for each data frame heard as listener: C2 C1 C0, byte.
;             It must be drained: a full outbox holds the loop up.
;   outbox 1: unused.
;
; Threads
;   Thread 1 receives. It follows the halves of a bit by polling both lines; a
;   bit ends after about 1.1 us of idle. Four halves are a sync bit, two or
;   three an ordinary one (KR20.17, the extra pulse). Eleven bits from a sync
;   go to the mailbox; bits with no sync before them do not (KR20.18).
;   Thread 0 acts on the frame and sends the reply, so the chip receives while
;   it sends (KR20.28, .29); one frame can wait in the mailbox meanwhile.
;
; Line timing: half = TICK = 62 cycles at 60 MHz (1.03 us), 52 at 50 MHz
;   (1.04 us), two cycles with both signals 0 between halves, 2 TICK idle
;   between bits, more than 6 TICK between frames; a frame is 44 TICK = 45.5
;   us. A reply ends at most 56 us after the frame it answers, or after the
;   frame sent before it if that ended later (KR20.8 task limit: 100 us).
;
; Limits: CLK_HZ 40 to 64 MHz. Input as in TASK.md: halves of 950 to 1500 ns,
;   gaps in a bit up to 200 ns, idle of at least 1.9 us after a bit.
;   237 words at every clock, so it runs on any tile.
;
; TASK.md facts relied on: KR20.1, .3 to .8, .10 to .23, .25, .28 to .50, .54.

        .equ CLK_HZ, 60000000
        .assert CLK_HZ >= 40000000, "hpil needs a clock of at least 40 MHz"
        .assert CLK_HZ <= 64000000, "hpil needs a clock of at most 64 MHz"
        .equ TICK, (CLK_HZ / 2000000 + 1) * 2   ; one half, a little over 1 us, an even number of cycles
        .equ RTICK, CLK_HZ / 4000000            ; receiver tick, 250 ns
        .equ LH, uo5
        .equ LL, uo6
        .equ PS, uo2                    ; class bit C0 (S)
        .equ PE, uo3                    ; class bit C1 (E)
        .equ PC2, uo4                   ; class bit C2
        .equ FULL, uo7

; Both threads start at 0; the second START changes nothing.
        start
        rds   r0
        andi  r0, 0x40
        beq   t0

; ---------------------------------------------------------------- thread 1
; r3 bits taken in, r4 halves of this bit, r5 line of the last half (0x08
; high, 0x10 low), r6 bits still to come (0 before the first sync: DJNZ then
; counts down from 65536, which no input reaches).

        ldi   r0, RTICK
        sett  r0
newbit: ldi   r4, 0
        ldi   r5, 0
poll:   inw   r0
        swap  r0
        andi  r0, 0x18
        beq   gap
        cmpi  r0, 0x18                  ; both high: the two inputs were not sampled together
        beq   poll
        setd  5                         ; the bit ends 1.0 to 1.25 us after the last active sample
        cmp   r0, r5
        beq   poll
        mov   r5, r0                    ; a new half
        inc   r4
        cmpi  r4, 4
        beq   sync
        cmpi  r4, 2
        bne   poll
        addi  r0, -16                   ; C = 1 if the second half is low: a one
        rcl   r3
        bra   poll
sync:   andi  r3, 1                     ; keep C2 only
        ldi   r6, 11
        bra   poll
gap:    bdr   endbit
        bra   poll
endbit: cmpi  r4, 2
        bcs   newbit                    ; nothing, or a lone pulse
        djnz  r6, more
        outb  r3                        ; eleven bits: into the mailbox
        swap  r3
        outr  PS, r3
        shr   r3
        outr  PE, r3
        shr   r3
        outr  PC2, r3
        set   FULL
more:   bra   newbit

; ---------------------------------------------------------------- thread 0
; r0 scratch                r1 role: 0 none, 1 listener, 2 talker
; r2 frame, D7..D0          r3 own address: 8 = none assigned, else 0x80 + n
; r4 the data frame sent last {byte, 0x80 + E}
; r5 {status byte, 0000000 q}, q = service request on
; r6 the next data record {byte, 0x80 + E}, 0 = none
; r7 source: 0 not sourcing; 1 the frame under way is the last; 2..9 SDI,
;    r7 - 1 characters to come; 0x8000 and more SDA

; ---- a record from the host
record: pop   r0
        pop   r2
        cmpi  r0, 2
        beq   status
        swap  r2
        ori   r2, 0x80
        or    r2, r0
        mov   r6, r2
        bra   idle
status: mov   r0, r5                    ; q stays as it is if rsv was 1 already
        shl   r0
        shl   r0
        bcs   st1
        ori   r5, 1                     ; rsv was 0: a new request, if rsv is 1 now
st1:    andi  r5, 1
        swap  r2
        mov   r0, r2
        shl   r0
        shl   r0
        bcc   st2                       ; rsv = 0: no request
        or    r2, r5
st2:    mov   r5, r2
        bra   idle

; ---- thread 0 starts here
t0:     ldi   r0, 0xFF
        outoe r0
        ldi   r3, 8

idle:   cmpi  r6, 0                     ; records first: "none waiting" is r6 = 0 and inbox empty
        bne   look
        bfne  record
look:   bp0   FULL, idle
        inb   r2
        clr   FULL
        tstp  PC2
        beq   data
        tstp  PE
        bne   idy                       ; identify: repeat, S added
        tstp  PS
        bne   ready

; ---- commands: act, repeat unchanged
        cmpi  r2, 0x90
        beq   clear                     ; IFC
        cmpi  r2, 0x9A
        beq   aau
        cmpi  r2, 0x80
        bcc   cmdtx
        mov   r0, r2
        xor   r0, r3
        andi  r0, 0x7F
        cmpi  r0, 0x20
        beq   lad
        cmpi  r0, 0x40
        beq   tad
        ldi   r0, 1
        cmpi  r2, 0x3F
        beq   unrole                    ; UNL: a listener no longer
        mov   r0, r2
        andi  r0, 0x60
        cmpi  r0, 0x40
        bne   cmdtx
        ldi   r0, 2                     ; TAD of another, UNT: a talker no longer
unrole: cmp   r0, r1
        bne   cmdtx
clear:  ldi   r1, 0
        ldi   r7, 0
cmdtx:  jmp   tx
aau:    ldi   r3, 8
        jmp   tx
lad:    ldi   r1, 1
        ldi   r7, 0
        jmp   tx
tad:    ldi   r1, 2
        jmp   tx

; ---- ready frames
ready:  cmpi  r1, 2
        bne   aad
        mov   r0, r2
        addi  r0, -0x60
        cmpi  r0, 4
        bcs   source
        cmpi  r2, 0x42
        bne   aad
        cmpi  r7, 0                     ; NRD
        beq   rdytx
        ldi   r7, 1
        bra   rdytx
aad:    mov   r0, r2
        addi  r0, -0x80
        cmpi  r0, 31
        bcc   rdytx                     ; not AAD 0..30
        cmpi  r3, 8
        bne   rdytx                     ; assigned already
        mov   r3, r2
        inc   r2
rdytx:  jmp   tx

; ---- SDA SST SDI SAI while talker: r0 = 0..3
source: clr   PS                        ; S of the first frame: the own request alone
        ldi   r7, 1
        cmpi  r0, 1
        bcs   sda
        beq   sst
        cmpi  r0, 2
        beq   sdi
        ldi   r2, 0x4E                  ; SAI
        bra   own
sst:    shr   r5                        ; the request ends here
        shl   r5
        mov   r2, r5
        bra   own1
sdi:    ldi   r7, 9
        bra   next

; ---- data frames
data:   cmpi  r7, 0
        beq   others
        swap  r2                        ; the last frame comes back
        ori   r2, 0x80
        inr   r0, PE
        or    r2, r0
        cmp   r2, r4
        bne   ete
next:   dec   r7
        beq   eto
        cmpi  r7, 9
        bcc   sda
        ldi   r2, 0                     ; SDI: XOR of the last r7 words of the table
        ldi   r0, own
        sub   r0, r7
        jmpr  r0
        xori  r2, 'K' ^ 'Y'
        xori  r2, 'Y' ^ '1'
        xori  r2, '1' ^ '3'
        xori  r2, '3' ^ '0'
        xori  r2, '0' ^ 'A'
        xori  r2, 'A' ^ 13
        xori  r2, 13 ^ 10
        xori  r2, 10
own:    swap  r2                        ; r2 = byte, E = 0
own1:   ori   r2, 0x80
own2:   mov   r4, r2                    ; r2 = {byte, 0x80 + E}
        outr  PE, r2
        clr   PC2
        swap  r2
        bra   idy

sda:    ldih  r7, 0x80
        mov   r2, r6
        beq   eto
        ldi   r6, 0
        bra   own2

eto:    ldi   r2, 0x40
        bra   endtx
ete:    ldi   r2, 0x41
endtx:  ldi   r7, 0
        set   PC2
        clr   PE
        set   PS
        bra   tx

others: cmpi  r1, 1
        bne   idy
        inr   r0, PE                    ; listener: C2 C1 C0 as it came in, the byte
        rdc   PS
        rcl   r0
        push  r0
        push  r2

; ---- send: class in PC2 PE PS, byte in r2 bits 7:0
idy:    inr   r0, PS                    ; data and identify frames: S or own request
        or    r0, r5
        outr  PS, r0
tx:     swap  r2
        ori   r2, 0x80                  ; the end marker, below D0
        rdc   PS
        rcr   r2
        rdc   PE
        rcr   r2
        rdc   PC2
        rcr   r2                        ; C2 C1 C0 D7..D0 1 0000
        ldi   r0, TICK
        sett  r0
        ldi   r0, 4                     ; the sync bit has four halves
        shl   r2
        bcc   low
high:   waitd 1
        clr   LL
        set   LH
        djnz  r0, low
        bra   pause
low:    waitd 1
        clr   LH
        set   LL
        djnz  r0, high
pause:  waitd 1
        clr   LH
        clr   LL
        waitd 1
        ldi   r0, 2
        shl   r2
        beq   sent                      ; only the marker was left
        bcc   low
        bra   high
sent:   waitd 4                         ; with the one of SETT, 6 ticks from this frame to the next
        jmp   idle
