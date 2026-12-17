; onewire_network.s -- Keyer as a 1-Wire bus master (T2-13).
;
; What it does
;   Thread 0 takes one message per transaction from its inbox and runs it on
;   the 1-Wire bus: a standard-speed reset (presence is left to the devices),
;   the ROM command byte at standard speed, then the ROM layer and the
;   transport bytes. Search ROM (F0h) and Conditional Search (ECh) run the
;   whole AN187 search, one reset + command + 64 triplets per pass, and push
;   every ROM found. At a discrepancy it repeats last pass's bit below
;   LastDiscrepancy, takes 1 at it and 0 above it; as in AN187's code, every
;   0 taken at a discrepancy (repeated or new) becomes the last zero. Match ROM sends the 7 bytes from the host and the CRC-8
;   it computes (X^8+X^5+X^4+1, reflected 0x8C, register from 0, LSB first).
;   After 3Ch / 69h every later slot of the transaction runs at overdrive.
;   Bits and bytes go least significant bit first.
;
; Pins
;   uio4 (OW): the 1-Wire line, open drain (OD 4): CLR pulls it low, SET
;   releases it to the board's pull-up. It is never driven high. The first
;   low is a reset pulse.
;
; Host interface (thread 0 inbox, messages back to back; outbox = results)
;   F0 | EC                    whole search; push the 8 bytes of every ROM
;                              found, in the order found, family byte first
;   33 W R d1..dW              reset, 33h, read ROM (push 8 bytes), write
;                              d1..dW, read R bytes (push each)
;   55 f s1..s6 W R d1..dW     reset, 55h, f s1..s6 CRC, write d, read R (push)
;   CC W R d1..dW              reset, CCh, write d, read R (push)
;   3C W R d1..dW              as CC; data and reads at overdrive
;   69 f s1..s6 W R d1..dW     as 55; ROM, data and reads at overdrive
;   Any other command byte is run as 55 (it is followed by 7 ROM bytes).
;
; Timing (all from CLK_HZ; times in units of 10 ns, SL(x) = slots of x)
;   600 us released after start, then the first reset
;   reset: 600 us low, then 600 us released before the next fall
;   standard slot: write 1 / read low 6 us, sample at 11 us after the fall,
;     write 0 low 75 us; next fall about 85 us after this fall
;   overdrive slot: write 1 / read low 1.2 us, sample at 1.78 us,
;     write 0 low 8 us; next fall about 10.7 us after this fall
;   Gaps between bytes (POP/PUSH waiting on the host) only lengthen the
;   recovery time, which has no maximum.
;
; Limits
;   No RAM: the search keeps the ROM in r2..r5. W = 0 and R = 0 are accepted.
;   The presence pulse is not checked. Overdrive timing needs CLK_HZ of about
;   20 MHz or more (at 4 MHz, the RTL run, only standard speed is in spec; the
;   overdrive constants are clamped so the file still assembles).
;   No WAITD: delays are counted loops (DJNZ on r7, one slot per count).
;   Uses thread 0 only.
;
; TASK.md facts relied on: KT13.1-KT13.9 (reset, presence, slot timing,
;   overdrive after 3Ch/69h, standard reset returns to standard speed),
;   KT13.10 (LSB first), KT13.11-KT13.12 (ROM layout, CRC-8 and its check
;   value 02 1C B8 01 00 00 00 -> A2), KT13.13-KT13.16 (ROM commands, search
;   triplets, AN187 search), KT13.19 (judge margins: reset >= 485 us,
;   release to next fall >= 490 us), KT13.22 (device hold of a 0: fall + 16 us
;   standard, fall + 3 us overdrive).

        .equ CLK_HZ, 60000000
        .equ OW, 4

; slots (2 core cycles each) in x units of 10 ns
        .equ SLDIV, 200000000

; reset: low 600 us, high 600 us
        .equ RST_LOW,  CLK_HZ * 60000 / SLDIV - 3
        .equ RST_HIGH, CLK_HZ * 60000 / SLDIV - 3

; standard speed: L1 600 (6 us), sample 1100, end 8500, L0 7500
        .equ S_N1, CLK_HZ * 600 / SLDIV - 4
        .equ S_N2, CLK_HZ * 1100 / SLDIV - CLK_HZ * 600 / SLDIV - 3
        .equ S_N3, CLK_HZ * 8500 / SLDIV - CLK_HZ * 1100 / SLDIV - 3
        .equ S_M1, CLK_HZ * 7500 / SLDIV - 4
        .equ S_M2, CLK_HZ * 8500 / SLDIV - CLK_HZ * 7500 / SLDIV - 3

; overdrive: L1 120 (1.2 us), sample 185, end 1050, L0 800
        .equ O_N1r, CLK_HZ * 120 / SLDIV - 4
        .equ O_N2r, CLK_HZ * 185 / SLDIV - CLK_HZ * 120 / SLDIV - 3
        .equ O_N3r, CLK_HZ * 1050 / SLDIV - CLK_HZ * 185 / SLDIV - 3
        .equ O_M1r, CLK_HZ * 800 / SLDIV - 4
        .equ O_M2r, CLK_HZ * 1050 / SLDIV - CLK_HZ * 800 / SLDIV - 3
; clamp to >= 1 (only matters below about 13 MHz, where overdrive is not used)
        .equ O_N1, O_N1r * (O_N1r > 0) + (O_N1r < 1)
        .equ O_N2, O_N2r * (O_N2r > 0) + (O_N2r < 1)
        .equ O_N3, O_N3r * (O_N3r > 0) + (O_N3r < 1)
        .equ O_M1, O_M1r * (O_M1r > 0) + (O_M1r < 1)
        .equ O_M2, O_M2r * (O_M2r > 0) + (O_M2r < 1)

        .assert S_N1 > 0, "CLK_HZ too low for the standard write-1 low"
        .assert S_N2 > 0, "CLK_HZ too low for the standard sample point"
        .assert S_M2 > 0, "CLK_HZ too low for the standard recovery"
        .assert RST_LOW < 65536, "CLK_HZ too high for the reset counter"

; ---------------------------------------------------------------- main
; registers in a transaction: r0 byte, r1 bit count, r2 count, r3 command
; then R, r4 speed (0 standard, 1 overdrive), r5 return address, r6 CRC,
; r7 delay counter.
start:  OD   OW                 ; open drain, line released
        LDW  r7, RST_HIGH       ; line high 600 us before the first reset
st_d:   DJNZ r7, st_d
main:   POP  r0                 ; command byte
        CMPI r0, 0xF0
        BEQ  search
        CMPI r0, 0xEC
        BEQ  search
        MOV  r3, r0
        CALL reset
        LDI  r4, 0              ; the ROM command is at standard speed
        CALL xbyte
        CMPI r3, 0x3C
        BEQ  odon
        CMPI r3, 0x69
        BNE  stdsp
odon:   LDI  r4, 1              ; overdrive from here to the next reset
stdsp:  CMPI r3, 0x33
        BEQ  rdrom
        CMPI r3, 0xCC
        BEQ  data
        CMPI r3, 0x3C
        BEQ  data
        LDI  r6, 0              ; Match ROM: 7 bytes from the host, then CRC
        LDI  r2, 7
mloop:  POP  r0
        CALL crc8
        CALL xbyte
        DJNZ r2, mloop
        MOV  r0, r6
        CALL xbyte
        BRA  data
rdrom:  LDI  r2, 8              ; Read ROM: 8 bytes to the outbox
rrloop: LDI  r0, 0xFF
        CALL xbyte
        PUSH r0
        DJNZ r2, rrloop
data:   POP  r2                 ; W
        POP  r3                 ; R
        TST  r2, r2
        BEQ  rdpart
wloop:  POP  r0
        CALL xbyte
        DJNZ r2, wloop
rdpart: TST  r3, r3
        BEQ  main
rloop:  LDI  r0, 0xFF
        CALL xbyte
        PUSH r0
        DJNZ r3, rloop
        BRA  main

; ---------------------------------------------------------------- search
; r0 = command << 8 | last zero, r1 = bit position 1..64, r2..r5 = ROM
; (bit 0 at r2[0]; a pass shifts the new bits in at r5[15]), r6 = last
; discrepancy, r7 = delay counter / scratch.
search: SWAP r0                 ; command in the high byte, last zero 0
        LDI  r6, 0              ; LastDiscrepancy = 0
spass:  CALL reset
        MOV  r1, r0
        SWAP r1
        LDIH r1, 1              ; r1 = 0x100 | command (stop bit)
scmd:   SHR  r1
        CALL bit_std
        CMPI r1, 1
        BNE  scmd
        SWAP r0                 ; last zero = 0
        ANDI r0, 0xFF
        SWAP r0
        LDI  r1, 1
trip:   SETC
        CALL bit_std            ; AND of the bits
        BCS  id1
        SETC
        CALL bit_std            ; AND of the complements
        BCS  dzero              ; 01: all 0
        CMP  r1, r6             ; 00: discrepancy
        BEQ  done1              ; i = LastDiscrepancy: take 1
        BCC  newz               ; i > LastDiscrepancy: take 0
        MOV  r7, r2             ; i < LastDiscrepancy: last pass's bit
        SHR  r7
        BCS  done1
newz:   SWAP r0                 ; a 0 taken at a discrepancy: last zero = i
        ANDI r0, 0xFF
        SWAP r0
        OR   r0, r1
dzero:  CLC
        BRA  dset
id1:    SETC
        CALL bit_std            ; 10: all 1 (11 never comes)
done1:  SETC
dset:   RCR  r5                 ; shift the direction bit in
        RCR  r4
        RCR  r3
        RCR  r2
        MOV  r7, r5
        SHL  r7                 ; C = direction
        CALL bit_std
        INC  r1
        CMPI r1, 65
        BNE  trip
        PUSH r2                 ; the ROM, family byte first
        SWAP r2
        PUSH r2
        SWAP r2
        PUSH r3
        SWAP r3
        PUSH r3
        SWAP r3
        PUSH r4
        SWAP r4
        PUSH r4
        SWAP r4
        PUSH r5
        SWAP r5
        PUSH r5
        SWAP r5
        MOV  r6, r0             ; LastDiscrepancy = last zero
        ANDI r6, 0xFF
        BNE  spass
        JMP  main

; ---------------------------------------------------------------- byte
; xbyte: exchange one byte at the speed in r4. r0 in = bits to send (0xFF
; to read), r0 out = the bits sampled (low byte). Uses r1, r5, r7.
xbyte:  RDLR r5
        LDI  r1, 8
        RCR  r0                 ; C = first bit to send
xloop:  CALL bit
        RCR  r0                 ; sampled bit in, next bit to send out
        DJNZ r1, xloop
        SWAP r0
        JMPR r5

; ---------------------------------------------------------------- bit
; One time slot. C in: 1 = write 1 or read, 0 = write 0. C out: the line
; sampled (write 1 / read) or 0 (write 0). Uses r7. t = slots after CLR.
bit:    TST  r4, r4             ; Z only, C kept
        BNE  bit_od
bit_std:
        CLR  OW                 ; t = 0: fall
        BCC  s_w0
        LDW  r7, S_N1
s_d1:   DJNZ r7, s_d1
        SET  OW                 ; t = SL(6 us)
        LDW  r7, S_N2
s_d2:   DJNZ r7, s_d2
        RDC  OW                 ; t = SL(11 us)
        LDW  r7, S_N3
s_d3:   DJNZ r7, s_d3
        RET                     ; t = SL(85 us)
s_w0:   LDW  r7, S_M1
s_d4:   DJNZ r7, s_d4
        SET  OW                 ; t = SL(75 us)
        LDW  r7, S_M2
s_d5:   DJNZ r7, s_d5
        RET                     ; t = SL(85 us), C = 0

bit_od: CLR  OW                 ; t = 0: fall
        BCC  o_w0
        LDW  r7, O_N1
o_d1:   DJNZ r7, o_d1
        SET  OW                 ; t = SL(1.2 us)
        LDW  r7, O_N2
o_d2:   DJNZ r7, o_d2
        RDC  OW                 ; t = SL(1.85 us)
        LDW  r7, O_N3
o_d3:   DJNZ r7, o_d3
        RET                     ; t = SL(10.5 us)
o_w0:   LDW  r7, O_M1
o_d4:   DJNZ r7, o_d4
        SET  OW                 ; t = SL(8 us)
        LDW  r7, O_M2
o_d5:   DJNZ r7, o_d5
        RET                     ; t = SL(10.5 us), C = 0

; ---------------------------------------------------------------- reset
; 600 us low, 600 us released (presence happens in the second half).
reset:  CLR  OW
        LDW  r7, RST_LOW
r_d1:   DJNZ r7, r_d1
        SET  OW
        LDW  r7, RST_HIGH
r_d2:   DJNZ r7, r_d2
        RET

; ---------------------------------------------------------------- CRC-8
; r6 = CRC-8 (Dallas/Maxim) of r6 and the byte r0; r0 kept. Uses r7.
crc8:   XOR  r6, r0
        LDI  r7, 8
c_lp:   SHR  r6
        BCC  c_nx
        XORI r6, 0x8C
c_nx:   DJNZ r7, c_lp
        RET
