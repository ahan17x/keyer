; ds243x.s: 1-Wire bus master (regular speed) for a Maxim DS2432, thread 0.
;
; What it does. Each host message is one 1-Wire transaction: reset pulse,
; presence sample, ROM command, function command and its bytes, then the
; read bytes and the waits the function needs. Bytes go least significant
; bit first, one time slot per bit (KT14.3, KT14.D4).
;
; Pin. uio4 only, open drain (OD 4): CLR pulls the line low, SET releases
; it to the pull-up. Never driven high (KT14.6). Released from reset until
; the first reset pulse.
;
; Host interface (thread 0 inbox/outbox), per message:
;   inbox  byte 0 = ROM command (KT14.5):
;            CCh                    Skip ROM: sends CCh
;            55h f s0 s1 s2 s3 s4 s5  Match ROM: sends 55h, the 7 bytes and
;                                   their CRC-8 computed here (X^8+X^5+X^4+1,
;                                   cleared register, LSB first; KT14.2, KT14.4)
;            33h                    Read ROM: sends 33h, reads 8 bytes
;          any other byte is sent as is and treated like Skip ROM.
;          then F and its parameters:
;            0Fh TA1 TA2 D0..D7     sends all 10, reads 2           (KT14.14, KT14.15)
;            AAh                    reads 13                        (KT14.17)
;            F0h TA1 TA2 N          sends TA1 TA2, reads N (1..255)  (KT14.22)
;            5Ah TA1 TA2 E/S        sends 3, idle 10.5 ms, reads 1  (KT14.18)
;            55h TA1 TA2 E/S M0..M19 sends 23, idle 10.5 ms, reads 1 (KT14.20)
;            33h TA1 TA2            sends 2, idle 12.5 ms, reads 1  (KT14.19)
;            A5h TA1 TA2            sends 2, reads 35, idle 2.5 ms, reads 23 (KT14.21)
;          any other F is sent alone and ends the message.
;   outbox 1 if a presence pulse was seen after the reset, else 0; then every
;          byte read, in order (Read ROM's 8 bytes first). The whole
;          transaction always runs; with no device the reads give FFh.
;
; Timing (one timer tick = 1 us = CLK_HZ / 1000000 cycles; the timer is
; restarted with SETT at every falling edge, so every edge is exact):
;   reset low 500 us, release, presence sample 68 us after the rise, next
;   falling edge 500 us after the rise (KT14.7, KT14.8, KT14.D2);
;   slot 70 us from falling edge to falling edge at least: write 1 and read
;   low 6 us, sample at 12 us, write 0 low 64 us (KT14.9 to KT14.13).
;   Waits are counted from a SETT after the last slot's end (70 us after
;   its falling edge, so after its rise).
;
; Limits. CLK_HZ a whole number of MHz, 4 MHz or more (the 1 us tick).
; No CRC-16 or SHA-1 work: the host supplies the MAC, the device's CRCs
; are passed through. N = 0 for F0h reads nothing. Thread 0 only.
;
; Facts relied on (TASK.md): KT14.1 KT14.2 KT14.3 KT14.4 KT14.5 KT14.6
; KT14.7 KT14.8 KT14.9 KT14.10 KT14.11 KT14.12 KT14.13 KT14.14 KT14.15
; KT14.17 KT14.18 KT14.19 KT14.20 KT14.21 KT14.22 KT14.D2 KT14.D4 KT14.D6.
;
; Registers: r0 byte, r1 CRC-8 then F, r2 bit count, r3 byte count, r4 first
; read count, r5 wait (250 us blocks), r6 ROM command then second read count,
; r7 timer period (one microsecond).

.equ CLK_HZ, 60000000
.equ TICK, CLK_HZ / 1000000           ; cycles per microsecond
.assert CLK_HZ % 1000000 == 0, "CLK_HZ must be a whole number of MHz"
.assert TICK >= 4, "CLK_HZ must be at least 4 MHz"

.equ LINE, 4                          ; uio4

; slot timing in microseconds from the falling edge
.equ T_LOW1, 6                        ; write 1 / read: release
.equ T_SAMP, 12                       ; read: sample
.equ T_LOW0, 64                       ; write 0: release
.equ T_SLOT, 70                       ; earliest next falling edge
; reset timing in microseconds
.equ T_RSTL, 500                      ; reset low
.equ T_PSMP, 68                       ; presence sample after the rise
.equ T_RSTH, 500                      ; rise to the next falling edge
; idle waits in units of 250 us
.equ W_10MS, 42                       ; 10.5 ms
.equ W_12MS, 50                       ; 12.5 ms
.equ W_2MS, 10                        ; 2.5 ms

start:
        ldw     r7, TICK
        od      LINE                  ; open drain, released

main:
        pop     r6                    ; ROM command
        call    reset                 ; C = line level at the presence sample
        ldi     r0, 1
        bcc     m_pres
        ldi     r0, 0
m_pres: push    r0
        mov     r0, r6
        call    xbyte                 ; ROM command
        cmpi    r6, 0x55
        beq     m_match
        cmpi    r6, 0x33
        bne     m_func
        ldi     r3, 8                 ; Read ROM: 8 bytes
m_rom:  ldi     r0, 0xFF
        call    xbyte
        push    r0
        djnz    r3, m_rom
        bra     m_func
m_match:
        ldi     r1, 0                 ; CRC-8 register
        ldi     r3, 7
m_mlp:  pop     r0
        call    crc8
        call    xbyte
        djnz    r3, m_mlp
        mov     r0, r1
        call    xbyte                 ; the CRC-8, as is

; Function command: r3 bytes to send, r4 to read, r5 wait blocks, r6 to read.
m_func:
        pop     r1                    ; F
        mov     r0, r1
        call    xbyte
        ldi     r3, 0
        ldi     r4, 0
        ldi     r5, 0
        ldi     r6, 0
        cmpi    r1, 0x0F              ; Write Scratchpad
        bne     f_1
        ldi     r3, 10                ;   TA1 TA2 D0..D7
        ldi     r4, 2                 ;   inverted CRC-16
f_1:    cmpi    r1, 0xAA              ; Read Scratchpad
        bne     f_2
        ldi     r4, 13                ;   TA1 TA2 E/S D0..D7 CRC-16
f_2:    cmpi    r1, 0xF0              ; Read Memory
        bne     f_3
        ldi     r3, 2                 ;   TA1 TA2; N read below
f_3:    cmpi    r1, 0x5A              ; Load First Secret
        bne     f_4
        ldi     r3, 3                 ;   TA1 TA2 E/S
        ldi     r5, W_10MS
        ldi     r6, 1
f_4:    cmpi    r1, 0x55              ; Copy Scratchpad
        bne     f_5
        ldi     r3, 23                ;   TA1 TA2 E/S MAC
        ldi     r5, W_10MS
        ldi     r6, 1
f_5:    cmpi    r1, 0x33              ; Compute Next Secret
        bne     f_6
        ldi     r3, 2                 ;   TA1 TA2
        ldi     r5, W_12MS
        ldi     r6, 1
f_6:    cmpi    r1, 0xA5              ; Read Authenticated Page
        bne     f_7
        ldi     r3, 2                 ;   TA1 TA2
        ldi     r4, 35                ;   data, FFh, CRC-16
        ldi     r5, W_2MS
        ldi     r6, 23                ;   MAC, CRC-16, AAh
f_7:
        cmpi    r3, 0                 ; send r3 bytes from the inbox
        beq     f_snd
f_slp:  pop     r0
        call    xbyte
        djnz    r3, f_slp
f_snd:  cmpi    r1, 0xF0
        bne     f_rd1
        pop     r4                    ; Read Memory: N, not sent
f_rd1:  cmpi    r4, 0                 ; read r4 bytes
        beq     f_wt
f_r1lp: ldi     r0, 0xFF
        call    xbyte
        push    r0
        djnz    r4, f_r1lp
f_wt:   cmpi    r5, 0                 ; line idle r5 * 250 us
        beq     f_rd2
f_wlp:  sett    r7                    ; each block timed from its own SETT,
        waitd   250                   ; which is after the last slot's rise
        djnz    r5, f_wlp             ; bound 50
f_rd2:  cmpi    r6, 0                 ; read r6 bytes
        beq     main
f_r2lp: ldi     r0, 0xFF
        call    xbyte
        push    r0
        djnz    r6, f_r2lp
        jmp     main

; ---------------------------------------------------------------- xbyte
; Send r0[7:0], LSB first, one slot per bit; returns in r0 the 8 bits
; sampled on the line (for r0 = FFh: the bits the device sent).
; Slot: C = 1 write 1 / read, C = 0 write 0; the sample is taken 12 us
; after the falling edge. Uses r0, r2 and r7.
xbyte:  andi    r0, 0xFF
        shr     r0                    ; C = bit 0
        ldi     r2, 8
xb_lp:  sett    r7                    ; timer restarted: tick = 1 us
        clr     LINE                  ; falling edge, t = 0
        waitd   T_LOW1
        wrc     LINE                  ; t = 6: release for a 1, stay low for a 0
        waitd   T_SAMP - T_LOW1
        rdc     LINE                  ; t = 12: sample
        waitd   T_LOW0 - T_SAMP
        set     LINE                  ; t = 64: release
        waitd   T_SLOT - T_LOW0       ; t = 70
        rcr     r0                    ; sample into bit 15, next bit into C
        djnz    r2, xb_lp             ; leaves C alone
        swap    r0                    ; the 8 samples, bit 0 first
        ret

; ---------------------------------------------------------------- reset
; Reset pulse and presence sample. Returns C = line level 68 us after the
; rise (0: presence). Returns 500 us after the rise. Uses r7 only.
reset:  sett    r7
        clr     LINE                  ; t = 0
        waitd   T_RSTL / 2
        waitd   T_RSTL - T_RSTL / 2
        set     LINE                  ; t = 500: rise
        waitd   T_PSMP
        rdc     LINE                  ; presence sample
        waitd   (T_RSTH - T_PSMP) / 2
        waitd   (T_RSTH - T_PSMP) - (T_RSTH - T_PSMP) / 2
        ret

; ---------------------------------------------------------------- crc8
; r1 = Dallas CRC-8 of r1 updated with byte r0 (LSB first, reflected
; polynomial 8Ch). r0 kept; uses r2, r4, r5.
crc8:   mov     r4, r0
        ldi     r2, 8
c8_lp:  mov     r5, r1
        xor     r5, r4
        shr     r1
        shr     r4
        andi    r5, 1
        beq     c8_nx
        xori    r1, 0x8C
c8_nx:  djnz    r2, c8_lp
        ret
