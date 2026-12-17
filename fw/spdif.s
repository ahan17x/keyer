; spdif.s: S/PDIF (IEC 60958 consumer, AES3 frame structure) transmitter.
;
; What it does. Sends a continuous biphase-mark stream of 48 kHz nominal
; frames (128 cells of P = CLK_HZ / 6,144,000 cycles, rounded) on uio4,
; two channels of 16-bit PCM. Frames 0-7 of the stream are idle (V = 1,
; samples 0); after that each stereo frame the host has written is sent
; once, in order, as a data frame (V = 0), and idle frames fill the gaps.
; The stream never stops. Z/X/Y preambles, slots 4-11 = 0, U = 0, the
; channel-status block (bits 2, 25 and 29 set: consumer, audio, copy
; permitted, 48 kHz, Level III) on C in both subframes, Z every 192 frames,
; even parity in slot 31.
;
; Pins. uio4: the S/PDIF line, push-pull (the serializer's pair 2, P).
; uio5: its complement (pair 2, N). No other pin is driven. Before the
; stream uio4 is released (the bench pull-up holds it high); the stream
; begins with a lead-in of 8 cells low, then the first preamble (a Z)
; starts with a rising edge.
;
; Host interface. Thread 0's inbox: stereo frames of 4 bytes, A low,
; A high, B low, B high (16-bit two's complement). The outbox is unused.
; Thread 1 is not used (stays stopped).
;
; How. Biphase-mark is NRZI over cells: the serializer in NRZI mode
; (a 0 is a transition) on pair 2, one timer tick per cell, sends every
; data slot d as the two cells (0, not d), so one byte is 4 slots and
; each preamble is a constant byte (X 0x36, Y 0x96, Z 0xC6). The
; serializer never runs dry (a frame of it never ends): each byte is
; queued while the previous one shifts out, and SERTX paces the loop.
; Inbox check: in each frame, after subframe A's last byte is queued
; (later than the start of that frame on the line), a non-empty inbox
; makes the next frame a data frame; its 4 bytes are popped at the start
; of that frame (the host's byte rate guarantees they are all there).
;
; Limits. P = CLK_HZ / 6,144,000 rounded must be at least 6 (CLK_HZ of
; about 34 MHz or more): the longest stretch of code between two queued
; bytes is 20 slots (40 cycles) and a byte is 8 cells (the simulator runs
; it at P = 4; 6 is the asserted margin). No WAITD is used,
; so --check-timing has nothing to check; the serializer sets every edge.
; The rate error is that of P (-2.3% at 60 MHz, +1.7% at 50 MHz).
;
; TASK.md facts relied on: K16.1-K16.7 (subframe, slots, preambles,
; biphase-mark, frame/block order), K16.8 (48 kHz frame rate, fs bits),
; K16.9 (V), K16.10, K16.11, K16.15 (channel status bits 2, 25, 29),
; K16.12 (Level III), K16.13 (cell = unit interval), K16.14 (192-frame
; block), K16.16 (128 cells a frame), K16.18 (IEC 60958 consumer),
; K16.19 (sigrok preamble names).

        .equ  CLK_HZ, 60000000
        .equ  P, (CLK_HZ + 3072000) / 6144000     ; cycles per cell, rounded
        .assert P >= 6, "P below 6 cycles: the byte loop would starve the serializer"
        .assert P <= 0xFFFF, "P does not fit the timer"

        .equ  SERCFG_NRZI_PAIR2, 0x81    ; mode 1 NRZI, no stuffing, rx off, pair 2 (uio4/uio5)
        .equ  PRE_X, 0x36                ; 11100010 as NRZI cells, LSB first
        .equ  PRE_Y, 0x96                ; 11100100
        .equ  PRE_Z, 0xC6                ; 11101000
        .equ  ZERO4, 0xAA                ; four data slots of 0
        .equ  LEADIN, 0xFF               ; 8 cells without a transition (J: uio4 low)

; Registers (thread 0):
;   r0 shift register for a coded byte   r1 sample being coded
;   r2 parity accumulator, tail byte     r3 loop count, temporary
;   r4 tail byte base of this frame      r5 next-frame data flag, then sample B
;   r6 forced-idle frames left           r7 frame number in the block (0-191)

start:  ldw   r0, P
        sett  r0                    ; one tick per cell
        ldi   r0, SERCFG_NRZI_PAIR2
        sercfg r0
        ldi   r7, 0
        ldi   r6, 7                 ; frames 0-7 idle: the check in frames 0-6 is skipped
        ldi   r5, 0
        seri  LEADIN

frame:  ; tail base: bit1 = not V, bit3 = not U = 1, bit5 = not C, bit7 = not P(V, C)
        ldi   r4, 0xAA              ; V = 0, C = 0
        cmpi  r7, 2
        beq   cbit
        cmpi  r7, 25
        beq   cbit
        cmpi  r7, 29
        bne   nocbit
cbit:   xori  r4, 0xA0              ; C = 1: not C = 0, parity flips
nocbit: ldi   r0, PRE_X
        cmpi  r7, 0
        bne   prea
        ldi   r0, PRE_Z
prea:   sertx r0
        ldi   r1, 0
        cmpi  r5, 0
        bne   data
        xori  r4, 0x82              ; idle: V = 1: not V = 0, parity flips
        bra   send
data:   pop   r1                    ; A low
        pop   r3                    ; A high
        swap  r3
        or    r1, r3
        pop   r5                    ; B low
        pop   r3                    ; B high
        swap  r3
        or    r5, r3
send:   seri  ZERO4                 ; slots 4-7
        seri  ZERO4                 ; slots 8-11
        call  sub16                 ; slots 12-31 of A
        mov   r1, r5                ; sample B (0 in an idle frame)
        ldi   r5, 0                 ; next frame: data if no forced idle and inbox not empty
        cmpi  r6, 0
        bne   chkd
        bfe   chkd
        ldi   r5, 1
chkd:   seri  PRE_Y
        seri  ZERO4
        seri  ZERO4
        call  sub16                 ; slots 12-31 of B
        inc   r7
        cmpi  r7, 192
        bne   blk
        ldi   r7, 0
blk:    cmpi  r6, 0
        beq   frame
        dec   r6
        bra   frame

; sub16: send the sample in r1 (slots 12-27, LSB first) and the tail byte
; (V U C P) with base r4. Each data bit d is the NRZI pair (0, not d):
; r0 collects 8 bits from the top, SWAP brings them to the low byte.
sub16:  not   r1
        ldi   r2, 0
        ldi   r3, 4
nib:    shr   r0                    ; first cell: 0 (a transition)
        shr   r1
        rcr   r0                    ; second cell: not d
        shr   r0
        shr   r1
        rcr   r0
        shr   r0
        shr   r1
        rcr   r0
        shr   r0
        shr   r1
        rcr   r0
        swap  r0
        sertx r0
        xor   r2, r0                ; bits 1, 3, 5, 7: the parity of the sample
        djnz  r3, nib               ; bound 4
        mov   r3, r2                ; fold bits 7, 5, 3, 1 into bit 7
        shl   r3
        shl   r3
        shl   r3
        shl   r3
        xor   r2, r3
        mov   r3, r2
        shl   r3
        shl   r3
        xor   r2, r3
        andi  r2, 0x80
        xor   r2, r4
        sertx r2
        ret
