; ltc.s: EBU longitudinal time code (25 pictures/s, 2000 bit/s), a generator
; and a reader that run at the same time and share nothing but code.
;
; Pins        uo5 (pin 21)  time code out, 0 at reset, logic level
;             ui3 (pin 11)  time code in, either polarity
; Threads     thread 0 = generator, thread 1 = reader. The host loads the
;             program and starts thread 0 at address 0; thread 0 starts
;             thread 1, which also begins at 0 and branches on its id.
;
; Host        inbox 0:  N, pp, ss, mm, hh, then 4 user bytes for each of the
;             N words (N = 1..255; N = 0 sends nothing). BCD, tens in 7:4,
;             pp bit 7 = bit 11 of the word, ss bit 7 = bit 27. User byte k:
;             3:0 = binary group 2k+1, 7:4 = group 2k+2. Messages may queue.
;             outbox 1: 9 bytes a word read: bits 0-63, bit 0 first and
;             lowest, then 0x00 (even number of zeros in the 80 bits) or
;             0x01 (odd: damaged). Outbox 0 stays empty.
;
; Generator   One timer tick is half a cell (250 us); every transition is the
;             instruction after its WAITD. The words of a message follow
;             without a gap. The last cell is closed by a transition, then
;             the line is still for 3 ms before the next message is taken.
; Reader      Times each interval between transitions in ticks of 125 us:
;             below 375 us half a cell, below 625 us a whole one, below
;             875 us one and a half (a transition was lost: the cell grid is
;             kept, the count starts again), longer is a break. A whole
;             interval in the middle of a cell moves the grid and restarts
;             the count. A word is reported at the middle transition of
;             bit 79, when bits 64-79 are the sync word and 80 cells came
;             since the last break and the last sync word.
;
; Limits      CLK_HZ from 1 MHz (a half cell is then 125 slots, the longest
;             path between two WAITDs 106) to 262 MHz (16-bit period). One
;             tile, 256 words or fewer: any tile. The user bytes of word n+1
;             must be in the inbox by bit 72 of word n. The time in a message
;             must be a valid one, its always-0 bits 0.
; Facts       KR37.1-KR37.6, KR37.8-KR37.16 of TASK.md.
;
; SPDX-License-Identifier: Apache-2.0

        .equ CLK_HZ, 60000000
        .equ HALF, (CLK_HZ + 2000) / 4000       ; half a cell, 250 us
        .equ QTR, (CLK_HZ + 4000) / 8000        ; reader's tick, 125 us
        .equ TX, uo5
        .equ RX, ui3
        .equ SYNC, 0xBFFC                       ; bits 64-79, bit 64 lowest
        .equ FRESH, 81                          ; cells still needed + 1
        .assert CLK_HZ >= 1000000, "ltc: CLK_HZ must be at least 1 MHz"
        .assert HALF <= 65535, "ltc: CLK_HZ is too high for the timer"

        rds   r4
        andi  r4, 0x40                  ; this thread's id
        beq   gen
        jmp   reader
gen:    start                           ; thread 1, at address 0

; ---------------------------------------------------------------- generator
; r0-r3  bits 0-15, 16-31, 32-47, 48-63 of the word    r5  words to go
; r4, r6, r7  scratch

idle:   pop   r5                        ; N
        call  load                      ; pp ss mm hh, where user bytes go
        ldi   r7, 4
down:   shr   r0                        ; and down to their own places
        shr   r1
        shr   r2
        shr   r3
        djnz  r7, down
        cmpi  r5, 0
        beq   idle
        call  load                      ; the first word's user bytes
        ldw   r4, HALF
        sett  r4

word:   call  even                      ; bit 59: bits 0-63 get an odd number
        swap  r6                        ; of ones, so the 80 an even number
        shl   r6                        ; of zeros
        shl   r6
        shl   r6
        xor   r3, r6
        mov   r4, r0
        call  send16
        mov   r4, r1
        call  send16
        mov   r4, r2
        call  send16
        mov   r4, r3
        call  send16

        mov   r4, r0                    ; one picture later
        ldw   r6, 0x0204
        call  bump
        mov   r0, r4
        bcc   timed
        mov   r4, r1
        ldw   r6, 0x0509
        call  bump
        mov   r1, r4
        bcc   timed
        mov   r4, r2
        ldw   r6, 0x0509
        call  bump
        mov   r2, r4
        bcc   timed
        mov   r4, r3
        ldw   r6, 0x0203
        call  bump
        mov   r3, r4
timed:
        ldi   r4, SYNC & 0xFF
        ldi   r7, 8
        call  send
        dec   r5
        beq   last
        call  load                      ; the next word's user bytes
last:   ldi   r4, SYNC >> 8
        ldi   r7, 8
        call  send
        cmpi  r5, 0
        bne   word

        inr   r6, TX                    ; close bit 79
        xori  r6, 1
        waitd 1
        outr  TX, r6
        waitd 12                        ; still for 3 ms
        bra   idle

; send r7 bits of r4, lowest first. Returns after the last middle.
send16: ldi   r7, 16
send:   inr   r6, TX
        xori  r6, 1
        waitd 1                         ; timing: the user bytes are in the inbox by now (TASK.md)
        outr  TX, r6                    ; the cell starts
        shr   r4
        bcc   zero
        xori  r6, 1
zero:   waitd 1
        outr  TX, r6                    ; the middle: a change for a 1
        djnz  r7, send
        ret

; r4: a word part with a two-digit number, units in 3:0, tens in 10:8.
; r6: the number's last value, same places. Adds 1; past the last value it
; becomes 0 and C = 1, else C = 0. The other bits stay.
bump:   ldw   r7, 0x070F
        xor   r4, r6
        setc
        tst   r4, r7
        beq   bumped                    ; it was the last: the digits are 0
        xor   r4, r6
        inc   r4
        mov   r6, r4
        andi  r6, 15
        cmpi  r6, 10
        bne   nocar
        ldi   r6, 0x100 - 10            ; units 10: carry into the tens
        add   r4, r6
nocar:  clc
bumped: ret

; four bytes from the inbox into r0-r3: bits 3:0 to 7:4, bits 7:4 to 15:12.
load:   ldi   r7, 4
ld1:    pop   r4
        shl   r4
        shl   r4
        shl   r4
        shl   r4
        mov   r6, r4
        shl   r6
        shl   r6
        shl   r6
        shl   r6
        or    r4, r6
        ldw   r6, 0xF0F0
        and   r4, r6
        not   r6
        and   r0, r6
        or    r4, r0
        mov   r0, r1                    ; the next part comes to r0
        mov   r1, r2
        mov   r2, r3
        mov   r3, r4
        dec   r7
        bne   ld1
        ret

; ------------------------------------------------------- used by both threads
; r6 = 1 if r0-r3 hold an even number of ones, else 0. Uses r4.
even:   mov   r4, r0
        xor   r4, r1
        xor   r4, r2
        xor   r4, r3
        mov   r6, r4
        swap  r6
        xor   r4, r6
        ldi   r6, 1
        andi  r4, 0xFF
        beq   ev3
ev1:    shr   r4
        bcc   ev2
        xori  r6, 1
ev2:    cmpi  r4, 0
        bne   ev1                       ; bound 7
ev3:    ret

; ------------------------------------------------------------------- reader
; r0-r4  the last 80 bits, oldest in r0 bit 0    r5  cells still needed + 1
; r6  scratch    r7  the tick, 125 us

reader: ldw   r7, QTR
rest:   call  fresh                     ; a break: wait for any transition
        bp1   RX, rest1
        wt1   RX
        bra   first
rest1:  wt0   RX
first:  sett  r7
        setd  7

cell:   call  edge                      ; at the start of a cell
        bcs   whole
        setc                            ; its middle: a 1
        call  shift
        ldw   r6, SYNC
        cmp   r4, r6
        bne   mid
        cmpi  r5, 1                     ; a sync word: 80 cells since the last?
        bne   short
        call  even
        push  r0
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
        push  r6
short:  call  fresh

mid:    call  edge                      ; in the middle of a 1
        bcc   cell
        call  fresh                     ; a cell cannot end here
        cmpi  r6, 2
        bcc   cell                      ; 1.5 cells: this is a cell's start
        bra   null                      ; a whole one: that was a 0 cell

whole:  cmpi  r6, 2
        bcs   null
        call  fresh                     ; 1.5 cells: this is a middle
        bra   mid
null:   clc
        call  shift
        bra   cell

; start again: 80 cells to come, and no sync word with a bit from before
; (it begins with a 0, so ones in r4 cannot be part of one)
fresh:  ldi   r5, FRESH
        ldw   r4, 0xFFFF
        ret

; C is the newest bit
shift:  rcr   r4
        rcr   r3
        rcr   r2
        rcr   r1
        rcr   r0
        djnz  r5, sh1
        inc   r5                        ; stays at 1: enough
sh1:    ret

; wait for the next transition. r6 = ticks since the last one - 3, C = 0 if
; that is negative (half a cell). At 7 ticks it is a break: to `rest`.
edge:   bp1   RX, edge1
        wt1t  RX
        bra   edge2
edge1:  wt0t  RX
edge2:  bcs   rest
        rdt   r6
        sett  r7
        setd  7
        addi  r6, 4
        ret
