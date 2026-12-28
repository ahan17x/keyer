; iso7816_t1.s: Keyer as a smart card (UICC) speaking ISO 7816-3 T=1
; ====================================================================
; What it does. The card's side of T=1 on one half-duplex I/O line. It
; measures the terminal's CLK, times the bits from it, receives a block
; NAD PCB LEN INF EDC, checks it (parity, EDC, NAD, PCB, LEN, N(S)), and
; answers each block with exactly one: an I-block from the host, an R-block,
; an S response, or an S(WTX request) the host ordered. INF goes to and
; comes from the host as it is on the wire; nothing is buffered here. The
; ATR and PPS are over before it starts (KR8.32).
;
; Pins
;   uio4 (4)   I/O, open drain with an outside pull-up: pulled low or
;              released, never driven high (KR8.7)
;   ui3  (11)  CLK from the terminal, 1 to 5 MHz (KR8.6)
;
; Host interface (thread 0, start at word 0; thread 1 is not used)
;   inbox   rate (0, 1, 2: 372, 64, 32 CLK cycles per etu), IFSC (1..254),
;           then one command after each record marked *:
;             00 LEN data.. / 20 LEN data..   answer I-block, M = 0 / 1
;             C3 n                            answer S(WTX request), INF n
;   outbox  00 LEN data.. v   I-block, M = 0; * if v = 00 (valid)
;           20 LEN data.. v   I-block, M = 1
;             (v = 01 or 02: parity, EDC or number of characters wrong. A block
;             wrong in NAD, PCB, N(S) or LEN > IFSC has no record)
;           80 *  send the last I-block again    90 *  the chain's next piece
;           C1 n / C0 / C2   IFS, RESYNCH, ABORT requests
;           E3 *  the terminal granted the WTX
;
; Rules: E, V and the last I-block as in KR8.20 to KR8.31. A block ends when
; no start bit has come for 12.5 etu (CWT is 12, KR8.8), so characters past
; LEN are seen and make it invalid. While a WTX request is out, everything
; but its response makes the card repeat it (KR8.30), without a record.
;
; Timing. The timer ticks every half etu, from a measurement over 256 to 744
; CLK periods. Bits are sampled in their middle (KR8.2). The answer starts
; 23 etu after the last start edge (BGT 22, KR8.10), or when the host's
; command comes, if later (BWT, KR8.11, is the host's to keep). Characters
; go out 11.5 etu apart (KR8.8, KR8.9).
;
; Limits. CLK_HZ from 40 to 88 MHz (asserted: every CLK edge must be seen, and
; 744 periods of a 1 MHz CLK must fit 16 bits). 256 words. The host must supply
; an I-block's bytes without pause and take the outbox faster than one byte per
; character (11 etu). A block cut short is answered once its record is filled.
;
; Relies on TASK.md facts KR8.1 to KR8.11, KR8.14 to KR8.24, KR8.26 to KR8.32.

        .equ CLK_HZ, 60000000           ; core clock; the etu itself is measured
        .equ CARD_MIN, 1000000          ; CLK range of the terminal
        .equ CARD_MAX, 5000000
        .equ IO, 4
        .equ CLK, 11
        .equ LOW, 23                    ; uo7, never written: always reads 0

        .equ N372, 744                  ; CLK periods measured: 4 half etus of 186
        .assert N372 * (CLK_HZ / CARD_MIN) < 65536, "the CLK measurement overflows 16 bits"
        .assert CLK_HZ >= 8 * CARD_MAX, "CLK_HZ too low to see every CLK edge"

; Registers that last
;   r7  half etu in core cycles
;   r6  {the card's last R-block: N(R) and code, flags}
;   r5  {INF of the last S(WTX request), IFSC}
        .equ FE, 0x50                   ; E, at the place of N(S) (40) and of N(R) (10)
        .equ FV, 0x20                   ; V
        .equ FW, 0x01                   ; an S(WTX request) waits for its response (bit 0, see is_s)
        .equ FP, 0x02                   ; the last I-block had M = 1, next piece not sent
        .equ FI, 0x08                   ; there is a last I-block (its N(S) is not V)

; ---------------------------------------------------------------- set-up
        od    IO                        ; open drain, released
        pop   r1                        ; rate
        pop   r5                        ; IFSC
        ldi   r6, 0                     ; E = V = 0
        ldw   r0, N372                  ; 372: 744 periods = 4 half etus
        ldi   r2, 2
        cmpi  r1, 0
        beq   meas
        ldw   r0, 1024                  ; 64: 512 periods, 32: 256: 16 half etus
        ldi   r2, 4
nshift: shr   r0
        djnz  r1, nshift
meas:   wtr   CLK
        nop                             ; as many slots after the edge as below
        rdcyc r3
count:  wtr   CLK
        djnz  r0, count
        rdcyc r7
        sub   r7, r3
scale:  shr   r7
        djnz  r2, scale
        adc   r7, r0                    ; r0 = 0: round to nearest

; ---------------------------------------------------------------- receive a block
;   r2  {INF of an S-block, PCB}; bit 7 = 0: an I-block record is open
;   r3  {parity or length error, exclusive-or of all characters}
;   r4  characters still to come after LEN; 0 = the block is complete
main:   ldi   r3, 1                     ; 1 until LEN has come: never "valid"
        ldi   r2, 0x80
        wtf   IO
        call  rxbyte
        mov   r4, r0                    ; NAD
        call  rxchar
        swap  r0
        or    r4, r0                    ; {PCB, NAD}
        call  rxchar                    ; LEN
        xori  r3, 1
        mov   r2, r4
        swap  r2                        ; {NAD, PCB}: a NAD not 00 fails every test below
        mov   r4, r0
        inc   r4                        ; INF and EDC
        mov   r1, r6
        andi  r1, FW
        bne   want_e3
        mov   r1, r6                    ; I-block with N(S) = E?
        andi  r1, 0x40
        xor   r1, r2
        ori   r1, 0x20
        xori  r1, 0x20
        beq   is_i
        mov   r1, r2                    ; R-block, code 0 to 2?
        ori   r1, 0x10
        xori  r1, 0x90
        cmpi  r1, 3
        bcs   is_r
        mov   r1, r2                    ; S request?
        xori  r1, 0xC0
        cmpi  r1, 4
        bcs   is_s
bad:    ldi   r2, 0x80                  ; no record; r4 is not 0
drain:  call  rxchar                    ; to the end of the line's characters
        bra   drain

is_r:   ldi   r1, 0                     ; LEN is 0
        bra   is_s
want_e3: cmpi r2, 0xE3                  ; r1 = FW = 1
        bne   bad
is_s:   andi  r1, 1                     ; r1 = PCB ^ C0: LEN is 1 for IFS and WTX, else 0
        inc   r1
        cmp   r1, r4
        bne   bad
        dec   r1
        beq   edc
        call  rxchar
        swap  r0
        or    r2, r0                    ; {INF, PCB}
        bra   edc

is_i:   mov   r1, r5                    ; LEN <= IFSC?
        andi  r1, 0xFF
        cmp   r1, r0
        bcs   bad
        mov   r1, r2
        andi  r1, 0x20
        push  r1                        ; the record: M, LEN
        push  r0
inf:    cmpi  r4, 1
        beq   edc
        call  rxchar
        push  r0
        dec   r4
        bra   inf

edc:    call  rxchar
        ldi   r4, 0                     ; complete
extra:  call  rxchar                    ; quiet now, or too many characters
        ldih  r3, 1
        bra   extra

; ---------------------------------------------------------------- one character
; rxchar waits for the next start edge; when none comes the block has ended
; and it goes to `ended` instead of returning. rxbyte: the edge has just
; been seen. r0 = the byte, r1 changed, r3 updated.
rxchar: wtft  IO
        bcs   ended
rxbyte: sett  r7                        ; ticks 1, 2, .. = half etus after the edge
        ldi   r1, 0
        ldw   r0, 0x0100                ; the 1 leaves with the ninth bit
        waitd 1
rxbit:  waitd 2                         ; 3, 5, .. 19: the middle of the bits
        bp0   IO, rxzero
        xori  r1, 1
rxzero: rdc   IO
        rcr   r0
        bcc   rxbit
        setd  6                         ; 25 = 12.5 etu: no further character
        shl   r0
        swap  r0
        xor   r3, r0
        shr   r1                        ; an odd number of 1s: parity error
        bcc   rxok
        ldih  r3, 1
rxok:   ret

; ---------------------------------------------------------------- the block has ended
ended:  setd  18                        ; 43: the answer starts 3 ticks later, at 23 etu
        ldi   r0, 2                     ; r0 = the verdict: 2 other
        cmpi  r4, 0
        bne   short
        ldi   r0, 0                     ; 0 valid
        inc   r4
short:  cmpi  r3, 0
        beq   judged
        ldi   r0, 1                     ; 1 parity, EDC
judged: cmpi  r2, 0x80
        bcc   norec
fill:   push  r0                        ; the missing data bytes, then v
        djnz  r4, fill
norec:  mov   r1, r6
        andi  r1, FW
        beq   nowtx

        cmpi  r0, 0                     ; a WTX request is out: E3 with its INF?
        bne   wtx
        mov   r1, r2
        xor   r1, r5
        ori   r1, 0xFF
        cmpi  r1, 0xFF
        bne   wtx
        xori  r6, FW
        push  r2                        ; E3
        bra   command

nowtx:  cmpi  r0, 0
        bne   send_r                    ; invalid: R(E), code r0
        cmpi  r2, 0x80
        bcs   got_i
        cmpi  r2, 0xC0
        bcs   got_r

; ---- S request: record it, answer with the same INF
got_s:  mov   r4, r2
        andi  r4, 1                     ; LEN
        beq   s_noinf
        mov   r1, r2
        andi  r1, 2
        bne   s_resp                    ; a WTX request is the card's: no record
        push  r2
        mov   r1, r2
        swap  r1
        push  r1
        bra   s_resp
s_noinf: push r2
        ori   r6, FP                    ; ABORT, RESYNCH: the card's chain ends
        xori  r6, FP
        cmpi  r2, 0xC0
        bne   s_resp
        ldi   r6, 0                     ; RESYNCH: E = V = 0
s_resp: ori   r2, 0x20
        bra   send

; ---- I-block
got_i:  xori  r6, FE
        mov   r1, r2
        andi  r1, 0x20
        beq   command                   ; M = 0: the host answers
send_r: mov   r1, r6                    ; R(E), code r0
        andi  r1, 0x10
        or    r1, r0
        swap  r1
        andi  r6, 0xFF                  ; kept for a repeat
        or    r6, r1
last_r: mov   r2, r6                    ; the card's last R-block
        swap  r2
        ori   r2, 0x80
        ldi   r4, 0
        bra   send

; ---- R-block: N(R) other than V is the N(S) of the last I-block
got_r:  ldi   r0, 0x80
        mov   r1, r2
        shl   r1
        xor   r1, r6
        andi  r1, FV
        beq   next
        mov   r1, r6
        andi  r1, FI
        beq   last_r
        xori  r6, FV                    ; the same N(S) again
        bra   ask
next:   mov   r1, r6
        andi  r1, FP
        beq   last_r
        ldi   r0, 0x90
ask:    push  r0

; ---------------------------------------------------------------- the host's answer
command: pop  r0
        cmpi  r0, 0xC3
        beq   cmd_wtx
        ori   r6, FI | FP
        cmpi  r0, 0
        bne   cmd_m
        xori  r6, FP                    ; M = 0
cmd_m:  mov   r2, r6
        andi  r2, FV
        shl   r2                        ; N(S) = V
        or    r2, r0
        xori  r6, FV
        pop   r4                        ; LEN
        bra   send
cmd_wtx: pop  r0
        andi  r5, 0xFF
        swap  r0
        or    r5, r0
        ori   r6, FW
wtx:    mov   r2, r5
        ori   r2, 0xFF
        xori  r2, 0x3C                  ; {INF, C3}
        ldi   r4, 1

; ---------------------------------------------------------------- send a block
;   r2 = {INF of an S-block, PCB}, r4 = LEN
send:   wt1t  LOW                       ; until the deadline that `ended` set
        sett  r7
        ldi   r3, 0
        ldi   r0, 0                     ; NAD
        call  txchar
        mov   r0, r2
        call  txchar
        mov   r0, r4
        call  txchar
        inc   r4
        bra   txmore
txinf:  mov   r0, r2                    ; an S-block's INF
        swap  r0
        cmpi  r2, 0x80
        bcc   txone
        pop   r0                        ; an I-block's, from the host
txone:  call  txchar
txmore: djnz  r4, txinf
        mov   r0, r3
        call  txchar
        jmp   main                      ; 10 etu after the last start edge

; txchar: send r0[7:0]; the start edge is 3 ticks after the last deadline,
; the return 20 ticks after the start edge. r0, r1 changed, r3 updated.
txchar: xor   r3, r0
        ldih  r0, 1                     ; the 1 leaves after the eighth bit
        ldi   r1, 0
        waitd 3                         ; timing: the host keeps the inbox filled during an I-block
        clr   IO
txbit:  shr   r0
        beq   txpar
        waitd 2
        wrc   IO
        bcc   txbit
        xori  r1, 1
        bra   txbit
txpar:  waitd 2
        outr  IO, r1
        waitd 2
        set   IO
        ret
