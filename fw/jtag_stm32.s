; jtag_stm32.s: Keyer as the JTAG probe of an STM32F10x (TASK T2-48).
;
; What it does. Thread 0 drives TCK, TMS and TDI and reads TDO. At start it
; clocks five TCK periods with TMS = 1 (Test-Logic-Reset from any state,
; KT48.8) and one with TMS = 0 (Run-Test/Idle). Then, for each message in
; the inbox, it does exactly one 9-bit IR scan and exactly one DR scan
; (IEEE 1149.1 TAP, KT48.2), returns to Run-Test/Idle and stops TCK low
; (KT48.13, KT48.14) until the next message:
;   RTI -1-> Select-DR -1-> Select-IR -0-> Capture-IR -0-> Shift-IR,
;   9 shifts (TMS = 1 on the last) -> Exit1-IR -1-> Update-IR
;   -1-> Select-DR -0-> Capture-DR -0-> Shift-DR, N shifts (TMS = 1 on the
;   last) -> Exit1-DR -1-> Update-DR -0-> Run-Test/Idle.
; No Pause state is ever entered (KT48.D1 to D5).
; The IR value is the 4-bit M3 instruction followed by 11111 (BYPASS of the
; boundary scan TAP), shifted LSB first (KT48.3, KT48.4, KT48.9).
;
; Pins. TCK = uo5 (pin 21), TMS = uo6 (pin 22), TDI = uo7 (pin 23),
; TDO = ui3 (pin 11, input).
;
; Host interface (thread 0 inbox, messages back to back; outbox replies):
;   0x0E IDCODE (1 byte): DR scan of 33 bits (TDI free). Outbox: 4 bytes,
;        the first 32 TDO bits, little-endian, first bit in bit 0.
;   0x0A DPACC / 0x0B APACC (6 bytes): byte 1 = request bits 2:0 (RnW,
;        A[3:2]), bytes 2-5 = DATA little-endian. DR scan of 36 bits: byte 1
;        bits 0..2, DATA bits 0..31, one bypass bit. Outbox: 5 bytes: ACK
;        (first 3 TDO bits, bits 7:3 = 0), then DATA (next 32 TDO bits),
;        little-endian (KT48.5, KT48.6, KT48.12).
;   0x0F BYPASS (2 bytes): byte 1 shifted as a DR scan of exactly 8 bits,
;        LSB first. Outbox: 1 byte, the 8 TDO bits, first in bit 0 (the two
;        bypass bits capture 0, KT48.11, so it reads byte 1 << 2).
;   No other byte 0 is expected.
;
; Timing. TCK runs at 100 kHz: half period H = CLK_HZ / 200000 cycles, one
; timer tick per half period (KT48.15: the rate is the judge's choice).
; Every edge is placed by WAITD 1 on the tick grid, so high phases are
; exactly H cycles and low phases are H cycles inside a scan (longer
; between messages, when TCK is stopped low). TMS and TDI are written
; at most 17 slots (34 cycles) after the falling edge, so at least H/2
; cycles before the next rising edge for H >= 70. TDO is read 2 cycles
; after the rising edge (the probe's sampling point; TDO changes only H/2
; after a falling edge, KT48.1, KT48.17). All inbox bytes of a message are
; popped and the outbox written while TCK is stopped low; the timer is
; restarted (SETT) before each message, so no blocking instruction lies
; inside a timed TCK period.
;
; Limits. CLK_HZ from 14 MHz (H >= 70, see above) to 13.1 GHz (H fits in
; 16 bits); tested at 60, 50 and 20 MHz. If the host stops draining the
; outbox, the probe waits in Run-Test/Idle with TCK low.
;
; TASK.md facts relied on: KT48.1, KT48.2, KT48.3, KT48.4, KT48.5, KT48.6,
; KT48.8, KT48.9, KT48.11, KT48.12, KT48.13, KT48.14, KT48.15 (unverified),
; KT48.17 (unverified), KT48.D1 to KT48.D5.
;
; Registers: r0 instruction (bits 3:0) and request bits (bits 10:8),
; r1 TMS / scratch, r2 scan register (in place: TDI bits leave at bit 0,
; TDO bits enter at bit 15), r3 bit count, r4 return address of irscan,
; r5 r6 data, r7 return address of shift/nav.

.equ CLK_HZ, 60000000
.equ H, CLK_HZ / 200000
.assert H >= 70, "CLK_HZ below 14 MHz: TMS/TDI setup of H/2 not met"
.assert H <= 65535, "CLK_HZ too high for a 16-bit timer period"

.equ TCK, uo5
.equ TMS, uo6
.equ TDI, uo7
.equ TDO, ui3

start:
        ldw   r1, H
        sett  r1
        ldi   r1, 0x1F          ; TMS 1,1,1,1,1 (Test-Logic-Reset), 0 (Run-Test/Idle)
        ldi   r3, 6
        call  nav

main:
        pop   r0                ; byte 0: M3 instruction
        cmpi  r0, 0x0E
        beq   idc
        pop   r5                ; byte 1
        cmpi  r0, 0x0F
        beq   byp
        ; DPACC / APACC: r0 = request bits << 8 | instruction, r6:r5 = DATA
        swap  r5
        or    r0, r5
        pop   r5
        pop   r1
        swap  r1
        or    r5, r1
        pop   r6
        pop   r1
        swap  r1
        or    r6, r1
        call  irscan
        mov   r2, r0
        swap  r2                ; request bits 2:0 in bits 2:0
        ldi   r3, 3
        call  sh0               ; ACK
        mov   r0, r2            ; ACK in bits 15:13
        mov   r2, r5
        ldi   r3, 16
        call  sh0               ; DATA 15:0
        mov   r5, r2
        mov   r2, r6
        ldi   r3, 16
        call  sh0               ; DATA 31:16
        mov   r6, r2
        ldi   r3, 1
        call  shx               ; boundary scan bypass bit, TMS = 1 -> Exit1-DR
        call  fin
        swap  r0
        shr   r0
        shr   r0
        shr   r0
        shr   r0
        shr   r0
        andi  r0, 7
        push  r0
        jmp   push4

idc:
        call  irscan
        ldi   r2, 0             ; TDI free: shift zeros
        ldi   r3, 16
        call  sh0               ; IDCODE 15:0
        mov   r5, r2
        ldi   r2, 0
        ldi   r3, 16
        call  sh0               ; IDCODE 31:16
        mov   r6, r2
        ldi   r3, 1
        call  shx               ; boundary scan bypass bit, TMS = 1 -> Exit1-DR
        call  fin
push4:
        push  r5
        swap  r5
        push  r5
        push  r6
        swap  r6
        push  r6
        jmp   main

byp:
        call  irscan
        mov   r2, r5
        ldi   r3, 8
        call  shx               ; 8 bits, TMS = 1 on the last -> Exit1-DR
        call  fin
        swap  r2                ; TDO bits 15:8 -> 7:0
        push  r2
        jmp   main

; irscan: restart the timer, Run-Test/Idle -> Shift-IR, 9-bit IR scan of
; 0x1F0 | instruction, then Update-IR -> Shift-DR. Uses r1 r2 r3 r4 r7.
irscan:
        rdlr  r4
        ldw   r1, H
        sett  r1                ; first tick H cycles from here
        ldi   r1, 0x03          ; TMS 1,1,0,0: Select-DR, Select-IR, Capture-IR, Shift-IR
        ldi   r3, 4
        call  nav
        mov   r2, r0
        andi  r2, 0x0F
        ori   r2, 0xF0
        ldih  r2, 0x01          ; 0x1F0 | instruction: M3 IR first, then BS BYPASS
        ldi   r3, 9
        call  shx               ; -> Exit1-IR
        ldi   r1, 0x03          ; TMS 1,1,0,0: Update-IR, Select-DR, Capture-DR, Shift-DR
        ldi   r3, 4
        call  nav
        jmpr  r4

; fin: Exit1-DR -> Update-DR -> Run-Test/Idle (tail call into nav).
fin:
        ldi   r1, 0x01          ; TMS 1, 0
        ldi   r3, 2
        jmp   nav

; shift r3 bits (1..16) of r2 in place, LSB first; TDO bits enter at bit 15.
; sh0: TMS = 0 on every bit. shx: TMS = 1 on the last bit. Uses r1 r3 r7.
shx:
        ldi   r1, 1
        bra   sh
sh0:
        ldi   r1, 0
sh:
        rdlr  r7
        shr   r2                ; C = first TDI bit
        djnz  r3, sh_more
        bra   sh_last
sh_more:
        call  clk0
        rcr   r2                ; TDO in at bit 15, C = next TDI bit
        djnz  r3, sh_more       ; bound 15
sh_last:
        call  clk
        rcr   r2
        jmpr  r7

; nav: r3 TCK periods with TMS = r1 bits LSB first, TDI = 0. Uses r1 r3 r7.
nav:
        rdlr  r7
nv:
        clc
        call  clk
        shr   r1
        djnz  r3, nv            ; bound 5
        jmpr  r7

; clk: one TCK period. In: C = TDI, TMS = r1 bit 0 (clk) or 0 (clk0).
; Out: C = TDO read at the rising edge. Returns just after the falling edge.
clk0:
        wrc   TDI
        clr   TMS
        bra   ck
clk:
        wrc   TDI
        outr  TMS, r1
ck:
        waitd 1                 ; rising edge on the tick
        set   TCK
        rdc   TDO
        waitd 1                 ; falling edge on the tick
        clr   TCK
        ret
