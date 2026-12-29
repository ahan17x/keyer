; hcs301.s: KeeLoq HCS301 code hopping encoder (Microchip DS21143B). One thread
; (T0), one tile, no serializer or capture; T1 is never started.
;
; What it does. Waits for a button, samples the four buttons 6.3 ms after the
; first edge, takes one EEPROM image from the inbox, counts SYNC up, clears
; OVR0/OVR1 on a wrap, reports 4 bytes, encrypts (528 rounds) or takes SEED
; when all four buttons are down, and sends 66-bit code words on PWM while any
; button is held, 1 slot in N by BSL. A button that was not in the sample
; resets it at once: PWM low, next image, RPT 0 again.
;
; Pins (KR35.17, KR35.32)
;   ui3 ui4 ui5 ui6   S0 S1 S2 S3, high = pressed
;   ui7               supply low (VLOW), read with the buttons
;   uo5               PWM, low when idle
;
; Host interface (thread 0)
;   inbox, 20 bytes an activation, least significant byte first: KEY 8, SYNC 2,
;     CONFIG 2, SER 4, SEED 4. SEED is popped before the first word only when
;     all four buttons are down; otherwise it stays in the inbox until the next
;     press, which drops it first. So a last image may lack its SEED.
;   outbox, 4 bytes an activation, before its first word: button code
;     (0000 S2 S1 S0 S3), new SYNC low, new SYNC high, new CONFIG bits 15:8.
;     The host must empty it: a full outbox stops the encoder.
;
; Timing, from CLK_HZ. The timer ticks in 100 us up to the sample, then in TE
; (400, 200 or 100 us by BSL). First word: 39 TE after the sample (10.2, 14.1
; or 21.9 ms after the press) or as soon as the encryption is done, whichever
; is later (at 2.5 MHz up to 22 ms after the press). A round is at most 36
; slots. While sending, the buttons are looked at every 5 to 13 slots, once a
; word after 21: a pulse of 42 cycles (17 us at 2.5 MHz) is never missed.
;
; Limits. CLK_HZ 2.2 MHz (the encryption must end by 26 ms) to 163 MHz (4 x
; 100 us in the 16-bit period). The auto-shutoff, the LED and the trip point
; bit are not implemented. Buttons are taken as up at reset.
;
; Facts used: KR35.1 to KR35.21, KR35.25 to KR35.28, KR35.30, KR35.32; test
; vectors KR35.23, KR35.24.
;
; Registers         image, encryption          sending
;   r0-r3           KEY, rotating right        66-bit word, bits 0-63, rotating
;   r4 r5           Y (r5 = bits 31:16)        counter; mask of the new buttons
;   r6              state, below               state, below
;   r7              scratch                    scratch
; r6: 3:0 button code, 4 VLOW, 6:5 BSL, 15:7 rounds to go - 1. After the
; encryption 15:7 is all ones, so bit 15 = "SEED still in the inbox"; while
; sending, bit 7 is RPT.

.equ CLK_HZ, 60000000
.equ T100,   (CLK_HZ + 5000) / 10000    ; cycles in 100 us
.assert CLK_HZ >= 2200000, "too slow: the encryption would end after 26 ms"
.assert 4 * T100 < 65536,  "too fast: 400 us does not fit the timer period"

.equ PWM,  uo5
.equ S0,   ui3
.equ S1,   ui4
.equ S2,   ui5
.equ S3,   ui6
.equ VLOW, ui7
.equ BTNS, 0x7800                       ; S3..S0 in the word INW reads

start:  ldw   r5, BTNS
idle:   call  tick                      ; tick leaves to press on a button
        bra   idle

; ---- wait for the next timer tick, watching for a button in r5 ----
; Keeps C. Leaves to press, not to the caller, when such a button is high.
tick:   setd  1
poll:   inw   r7
        tst   r7, r5
        bne   press
        bdr   tickx
        bra   poll
tickx:  ret

; ---- an activation: time 0 ----
press:  clr   PWM
        ldw   r7, T100
        sett  r7
        waitd 63                        ; 6.3 ms: past the bounce
        mov   r5, r6                    ; bit 15: the last SEED is still queued
        ldi   r6, 0x3C                  ; becomes 15 << 7: 16 rounds
        rdc   VLOW
        rcl   r6
        rdc   S2
        rcl   r6
        rdc   S1
        rcl   r6
        rdc   S0
        rcl   r6
        rdc   S3
        rcl   r6

        shl   r5
        bcc   image
        call  rd32                      ; drop it
image:  call  rd32                      ; KEY
        mov   r0, r4
        mov   r1, r5
        call  rd32
        mov   r2, r4
        mov   r3, r5
        call  rd32                      ; r4 = SYNC, r5 = CONFIG

        inc   r4
        bne   report
        swap  r5                        ; SYNC wrapped: OVR0 is bit 2, OVR1 bit 3
        mov   r7, r5
        andi  r7, 4
        bne   ovr
        mov   r7, r5
        andi  r7, 8
ovr:    xor   r5, r7                    ; clear OVR0 if set, else OVR1
        swap  r5

report: mov   r7, r6
        andi  r7, 0x0F
        push  r7
        push  r4
        mov   r7, r4
        swap  r7
        push  r7
        mov   r7, r5
        swap  r7
        push  r7
        andi  r7, 0x60                  ; BSL1 BSL0
        or    r6, r7

        cmpi  r7, 0x20                  ; BSL 0: C = 1; BSL 1: Z = 1
        ldw   r7, T100
        bne   te1
        shl   r7                        ; 200 us (C = 0)
te1:    bcc   te2
        shl   r7                        ; 400 us
        shl   r7
te2:    sett  r7                        ; from here a tick is one TE
        setd  38                        ; not before 10 ms after the press

        call  addbtn                    ; plaintext: code, OVR, DISC, SYNC
        mov   r7, r6
        andi  r7, 0x0F
        cmpi  r7, 0x0F
        beq   hop                       ; all four: no encryption
        call  crypt                     ; 16 rounds
        call  crypt                     ; 512 rounds
hop:    mov   r0, r4
        mov   r1, r5
        call  rd32                      ; SER
        call  addbtn
        mov   r2, r4
        mov   r3, r5
        mov   r7, r6
        shl   r7
        bcs   mask
        call  rd32                      ; all four: SEED in place of the code
        mov   r0, r4
        mov   r1, r5

mask:   mov   r5, r6                    ; buttons not in the sample, as in INW
        not   r5
        andi  r5, 0x0F
        shr   r5
        bcc   mask1
        ori   r5, 8
mask1:  swap  r5
        shl   r5
        shl   r5
        shl   r5
        xori  r6, 0x80                  ; RPT = 0 (bit 7 was 1)
early:  bdr   word
        bra   early

; ---- one code word and its gap: 270 N ticks, every edge right after one ----
word:   ldi   r4, 12
pre:    call  tick
        set   PWM
        call  tick
        clr   PWM
        djnz  r4, pre
        ldi   r4, 9                     ; header: 10 TE with the tick in bit
head:   call  tick
        djnz  r4, head

        ldi   r4, 66
bit:    cmpi  r4, 3
        bcs   status
        mov   r7, r0                    ; r0-r3 one bit right, C = the bit out
        shr   r7
        inw   r7                        ; a look at the buttons on the way, as
        tst   r7, r5                    ; in tick, halves the longest gap
        bne   press
        rcr   r3
        rcr   r2
        rcr   r1
        rcr   r0
        bra   send
status: cmpi  r4, 2
        ldi   r7, 0x10                  ; VLOW
        beq   stat1
        ldi   r7, 0x80                  ; RPT
stat1:  and   r7, r6
        neg   r7                        ; C = the bit
send:   call  tick
        set   PWM
        call  tick
        bcc   zero
        clr   PWM                       ; 1: high 1 TE
zero:   call  tick
        clr   PWM                       ; 0: high 2 TE
        dec   r4
        bne   bit

        ori   r6, 0x80                  ; RPT = 1 from now on
        ldi   r4, 39                    ; ticks to the next word's first: 39 + 270 (N - 1)
        mov   r7, r6
        andi  r7, 0x60
        beq   gap
        ldw   r4, 309
        cmpi  r7, 0x60
        bne   gap
        ldw   r4, 849
gap:    call  tick
        djnz  r4, gap
        ldw   r4, BTNS
        inw   r7
        tst   r7, r4
        bne   word                      ; still held
        jmp   start

; ---- r4, r5 = the next four inbox bytes ----
rd32:   pop   r4
        pop   r7
        swap  r7
        or    r4, r7
        pop   r5
        pop   r7
        swap  r7
        or    r5, r7
        ret

; ---- r5 bits 15:12 = S2 S1 S0 S3 ----
addbtn: shl   r5
        shl   r5
        shl   r5
        shl   r5
        mov   r7, r6
        andi  r7, 0x0F
        ori   r7, 0x10                  ; a marker behind the four bits
add1:   shr   r7
        beq   add2
        rcr   r5
        bra   add1
add2:   ret

; ---- KEELOQ rounds on Y = r5:r4 with the key r3:r0; count in r6 15:7 ----
; With a = y31, b = y26, c = y20, d = y9, e = y1, the function 0x3A5C742E is
;   a = 1:  c ^ (b ^ c ? e : d)
;   a = 0:  d ^ (b ^ d ? c : e)
; It is xored into y0, which the shift drops. 27 to 36 slots a round.
crypt:  mov   r7, r5
        shl   r7                        ; C = a until the end of the function
        mov   r7, r4
        swap  r7
        andi  r7, 0x02                  ; d
        bcc   nlf1
        mov   r7, r5
        andi  r7, 0x10                  ; c
nlf1:   beq   nlf2
        xori  r4, 1
        mov   r7, r5
        swap  r7
        andi  r7, 0x04                  ; b
        beq   nlf4
        bra   nlf3
nlf2:   mov   r7, r5
        swap  r7
        andi  r7, 0x04                  ; b
        bne   nlf4
nlf3:   bcc   nlf5                      ; equal: a ? d : e
        mov   r7, r4
        swap  r7
        andi  r7, 0x02                  ; d
        bra   nlf6
nlf4:   bcs   nlf5                      ; different: a ? e : c
        mov   r7, r5
        andi  r7, 0x10                  ; c
        bra   nlf6
nlf5:   mov   r7, r4
        andi  r7, 0x02                  ; e
nlf6:   beq   nlf7
        xori  r4, 1
nlf7:   mov   r7, r4
        xor   r7, r5                    ; y16
        xor   r7, r0                    ; key bit
        shr   r7
        rcr   r5
        rcr   r4
        mov   r7, r0                    ; the key one bit on
        shr   r7
        rcr   r3
        rcr   r2
        rcr   r1
        rcr   r0
        addi  r6, -128                  ; C = 0 when the count was 0; it is 511 then
        bcs   crypt
        ret
