; tdm_audio.s: TDM ("DSP mode") audio transmitter, bus master, thread 0.
;
; What it does
;   Drives BCLK, FSYNC and DATA of a TDM bus: fs = FS_HZ, 64 BCLK cycles
;   per frame, 4 slots of 16 bits, two's complement, MSB first. Data and
;   FSYNC change just after the falling edge of BCLK; a receiver captures
;   on the rising edge. FSYNC is high for one bit, the bit before slot 0's
;   MSB (offset 1): the lead-in bit for frame 1, then the last bit (slot 3,
;   bit 0) of every frame. Frames follow back to back and BCLK never stops.
;
; Pins (outputs only)
;   BCLK  uo5 (pin 21), FSYNC uo6 (pin 22), DATA uo7 (pin 23). All low at
;   reset; the first rising edge of BCLK has FSYNC high and DATA low.
;
; Host interface (thread 0)
;   Inbox: 8 bytes per frame, slot 0 high byte, slot 0 low byte, ...,
;   slot 3 low byte; the host writes whole frames only. During the FSYNC
;   bit before each frame (its high half) the program looks at the inbox:
;   a byte there means the frame carries the next 8 bytes, otherwise the
;   frame is silence (all slots 0x0000). Bytes are popped one at a time,
;   each in the high half of the bit before the byte's first bit, with
;   POPNB, so the clock never waits; the frame's other 7 bytes must arrive
;   within 8 bit times each of the one before (the host's 64 cycles per
;   byte gives that). A byte that is missing anyway is sent as 0x00.
;   Outbox: not used. Thread 1: not used. The program never halts.
;
; Timing
;   The thread's timer ticks every half bit, HALF = CLK_HZ / (128 FS_HZ)
;   rounded to the nearest cycle; each tick is one BCLK edge, so every BCLK
;   period is exactly 2 HALF cycles: 118 at 60 MHz (bit period 117.19,
;   +0.69%), 98 at 50 MHz (97.66, +0.35%); with FS_HZ = 2000, 468 and 390.
;   High and low halves are HALF or HALF +- 1 cycles (core slot parity).
;
; Limits
;   Needs HALF >= 30 cycles (the longest half-bit path is 13 slots);
;   asserted below. FS_HZ and CLK_HZ give HALF < 65536.
;
; TASK.md facts relied on: K4.1, K4.2, K4.3, K4.4, K4.5, K4.6, K4.7,
;   K4.10, K4.12, K4.13, K4.14, K4.15.

.equ CLK_HZ, 60000000
.equ FS_HZ, 8000

.equ HALF, (CLK_HZ + 64 * FS_HZ) / (128 * FS_HZ)   ; half bit, nearest cycle
.assert HALF >= 30, "half bit too short for the half-bit paths"
.assert HALF < 65536, "half bit does not fit the timer"

.equ BCLK, uo5
.equ FSYNC, uo6
.equ DATA, uo7

; r0  shift register: the current byte in bits 15:8, MSB first
; r1  bits left in the frame, including the one being sent (64..1)
; r3  1 = this frame carries inbox data, 0 = silence
; r4  timer period, scratch
; r6  scratch

start:
        ldw     r4, HALF
        sett    r4              ; tick every half bit
        set     FSYNC           ; lead-in bit: FSYNC high, DATA low
        waitd   1
        set     BCLK            ; first rising edge announces frame 1

newframe:                       ; high half of an FSYNC bit: decide the frame
        ldi     r3, 0
        bfe     nf_silent
        ldi     r3, 1
nf_silent:
        ldi     r1, 64

loadbyte:                       ; high half of the bit before a byte
        ldi     r0, 0
        cmpi    r3, 0
        beq     bit
        popnb   r0              ; a missing byte stays 0
        swap    r0              ; byte to bits 15:8

bit:
        waitd   1               ; falling edge of BCLK
        clr     BCLK
        shl     r0              ; next data bit in C
        wrc     DATA
        cmpi    r1, 1           ; last bit of the frame carries FSYNC
        bne     fs_low
        set     FSYNC
        bra     fs_done
fs_low:
        clr     FSYNC
fs_done:
        waitd   1               ; rising edge of BCLK: receiver captures
        set     BCLK
        dec     r1
        beq     newframe        ; that was the frame's FSYNC bit
        mov     r6, r1
        andi    r6, 7
        beq     loadbyte        ; next bit starts a byte
        bra     bit
