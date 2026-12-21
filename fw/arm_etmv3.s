; arm_etmv3.s: Keyer as an ARM ETMv3 trace source (Thumb state) on a
; Serial Wire Output in UART/NRZ mode (TASK.md T2-57).
;
; What it does. Thread 0 reads trace events from its inbox and sends each as
; ETMv3 packet bytes on TRACESWO, UART 8N1 at 115200 baud, formatter bypassed
; (raw ETMv3 bytes on the wire). After the stop bit of a command's last byte
; has lasted a full bit it pushes the command byte to the outbox.
;
; Pins. TRACESWO = uo5 (pin 21): idle high, start bit 0, 8 data bits LSB
; first, stop bit 1, not inverted. No other pin is used. uo5 is driven high
; by the first instruction (cycle 0); the first start bit is two bit times
; later.
;
; Host interface (thread 0 inbox, judge sends only valid arguments):
;   01                  A-sync          -> 00 00 00 00 00 80
;   02 R A0 A1 A2 A3    I-sync          -> 08, (R << 5) + 1, A0+1, A1, A2, A3
;   03 A0 A1 A2 A3 X    branch to A     -> 1 to 5 address bytes (alternative
;                                          encoding), + exception byte X << 1
;                                          when X != 0
;   04 E N              atoms           -> BC per 15 E, then 80 + N<<6 + E<<2
;   05                  trigger         -> 0C
;   06                  exception entry -> 7E
;   07                  exception exit  -> 76
;   Outbox: the command byte (01..07), once per command, one bit time after
;   the stop bit of its last wire byte began.
;
; Limits. Bit period P = round(CLK_HZ / 115200) cycles (521 at 60 MHz, 434
; at 50 MHz), one timer tick per bit; every edge is on the tick grid. Bytes
; of one command follow back to back (no idle); between commands the line
; idles one bit time. A full outbox drops the command byte (PUSHNB) rather
; than stall the wire. Branch exception numbers 1..15 only; I-sync without
; context ID or cycle count; Thumb state only.
;
; Facts relied on (TASK.md): KT57.1 to KT57.3 (UART line), KT57.4 (formatter
; bypass, raw bytes), KT57.5 (packet table), KT57.6 (A-sync), KT57.7 and
; KT57.8 (I-sync header, reason codes), KT57.9 (format-1 P-header), KT57.10
; to KT57.14 (branch address compression, exception byte, X range 1..15,
; the reference-bit-6 rule for one-byte packets), KT57.15 (inter-byte gap),
; KT57.16 (exception number range).
;
; Registers: r0 byte to send / scratch, r1 tx bit count / scratch,
; r2:r3 shift copy / D, r4:r5 address A (lo:hi), r6:r7 reference address.

        .equ CLK_HZ, 60000000
        .equ BAUD, 115200
        .equ P, (CLK_HZ + BAUD / 2) / BAUD     ; bit period in cycles, rounded
        .equ TXD, uo5
        .assert P >= 64, "clock too low for the per-bit loop"
        .assert P <= 65535, "bit period does not fit the timer"

        .org 0
start:  set   TXD                 ; idle high from cycle 0
        ldw   r1, P
        sett  r1                  ; one tick per bit
        waitd 1                   ; a full bit of idle before anything else

main:   pop   r0                  ; command byte
        cmpi  r0, 1
        beq   asyncp
        cmpi  r0, 2
        beq   isync
        cmpi  r0, 3
        beq   branch
        cmpi  r0, 4
        beq   atoms
        cmpi  r0, 5
        beq   trig
        cmpi  r0, 6
        beq   excin
        cmpi  r0, 7
        beq   excout
        jmp   main                ; not sent by the judge: ignore

; ---- end of a command: r0 = command byte --------------------------------
done:   waitd 1                   ; the stop bit has lasted a full bit
        pushnb r0
        jmp   main

; ---- 01 A-sync: five 00 then 80 (KT57.6) ---------------------------------
asyncp:  ldi   r2, 5
as1:    ldi   r0, 0
        call  tx
        djnz  r2, as1
        ldi   r0, 0x80
        call  tx
        ldi   r0, 1
        jmp   done

; ---- 02 I-sync: 08, (R << 5) + 1, A0+1, A1, A2, A3 (KT57.7, KT57.8) ------
isync:  ldi   r0, 0x08
        call  tx
        pop   r0                  ; R
        shl   r0
        shl   r0
        shl   r0
        shl   r0
        shl   r0
        ori   r0, 1
        call  tx
        call  getaddr             ; r4:r5 = A
        mov   r6, r4              ; reference = A
        mov   r7, r5
        mov   r0, r4
        ori   r0, 1               ; Thumb bit
        call  tx
        mov   r0, r4
        swap  r0
        call  tx
        mov   r0, r5
        call  tx
        mov   r0, r5
        swap  r0
        call  tx
        ldi   r0, 2
        jmp   done

; ---- 04 atoms: format-1 P-headers (KT57.9) -------------------------------
atoms:  pop   r2                  ; E
        pop   r3                  ; N
at1:    cmpi  r2, 16
        bcs   atl                 ; E <= 15
        ldi   r0, 0xBC            ; 15 E, 0 N
        call  tx
        addi  r2, -15
        bra   at1                 ; bound 4
atl:    mov   r0, r2
        shl   r0
        shl   r0
        ori   r0, 0x80
        mov   r1, r3
        beq   at2
        ori   r0, 0x40
at2:    call  tx
        ldi   r0, 4
        jmp   done

; ---- 05 to 07: one-byte packets -------------------------------------------
trig:   ldi   r0, 0x0C
        call  tx
        ldi   r0, 5
        jmp   done
excin:  ldi   r0, 0x7E
        call  tx
        ldi   r0, 6
        jmp   done
excout: ldi   r0, 0x76
        call  tx
        ldi   r0, 7
        jmp   done

; ---- 03 branch (KT57.10 to KT57.14) --------------------------------------
branch: call  getaddr             ; r4:r5 = A
        mov   r2, r4
        xor   r2, r6              ; D low
        mov   r3, r5
        xor   r3, r7              ; D high
        ldi   r1, 5
        ldw   r0, 0xF800          ; D[31:27]
        tst   r3, r0
        bne   bhave
        ldi   r1, 4
        ldw   r0, 0xFFF0          ; D[31:20]
        tst   r3, r0
        bne   bhave
        ldi   r1, 3
        mov   r0, r3              ; D[31:16]
        bne   bhave
        ldw   r0, 0xE000          ; D[15:13]
        tst   r2, r0
        bne   bhave
        ldi   r1, 2
        ldw   r0, 0xFF80          ; D[12:7]
        tst   r2, r0
        bne   bhave
        mov   r0, r6              ; one byte would do; KT57.14: not when
        andi  r0, 0x40            ; reference bit 6 = 1 and A bit 6 = 0
        beq   bone
        mov   r0, r4
        andi  r0, 0x40
        beq   bhave               ; r1 = 2
bone:   ldi   r1, 1
bhave:  mov   r6, r4              ; reference = A
        mov   r7, r5
        mov   r2, r4              ; r2:r3 = A, shifted 7 bits per byte
        mov   r3, r5
        pop   r4                  ; X
        mov   r5, r1              ; r5 = n
        mov   r0, r4
        beq   bnoe
        cmpi  r5, 1               ; an exception needs at least 2 bytes
        bne   bnoe
        ldi   r5, 2
bnoe:   ldi   r1, 0               ; r1 = last byte's flags
        mov   r0, r4
        beq   bne1
        ori   r1, 0x40            ; E
bne1:   cmpi  r5, 5
        bne   bne5
        ori   r1, 0x10            ; byte 5 is 0 E 0 1 A[31:28]
bne5:   swap  r1
        mov   r0, r4
        shl   r0                  ; exception byte 0 0 0 X[3:0] 0
        or    r0, r1
        mov   r4, r0              ; r4 = flags << 8 | exception byte
        mov   r0, r2              ; byte 1: C A[6:1] 1
        andi  r0, 0x7E
        ori   r0, 1
        cmpi  r5, 1
        beq   bb1
        ori   r0, 0x80
bb1:    call  tx
        dec   r5
        beq   bend
bmid:   call  shr7
        dec   r5
        beq   blast
        mov   r0, r2              ; middle byte: 1 A[k+6:k]
        ori   r0, 0x80
        call  tx
        bra   bmid
blast:  mov   r1, r2              ; last byte: 0 E A[k+5:k] (or 0 E 0 1 A[31:28])
        andi  r1, 0x3F
        mov   r0, r4
        swap  r0
        or    r0, r1
        call  tx
        mov   r0, r4
        andi  r0, 0xFF
        beq   bend
        call  tx                  ; exception information byte
bend:   ldi   r0, 3
        jmp   done

; ---- getaddr: r4:r5 = four inbox bytes, little-endian (uses r0) ----------
getaddr: pop  r4
        pop   r0
        swap  r0
        or    r4, r0
        pop   r5
        pop   r0
        swap  r0
        or    r5, r0
        ret

; ---- shr7: r2:r3 >>= 7 (uses r1) ------------------------------------------
shr7:   ldi   r1, 7
s7:     shr   r3
        rcr   r2
        djnz  r1, s7
        ret

; ---- tx: send r0[7:0] as one 8N1 frame on TXD (uses r0, r1) --------------
; The start bit waits for the next tick after SETD 0: right at the end of
; the previous stop bit if that is still on the line, else at the next tick
; of the idle line. Every write follows its WAITD by one slot.
tx:     ldih  r0, 1               ; bit 8 = stop bit
        ldi   r1, 10
        setd  0
        clc                       ; start bit
txb:    waitd 1
        wrc   TXD
        shr   r0                  ; C = next bit
        djnz  r1, txb
        ret
