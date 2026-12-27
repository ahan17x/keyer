; SPI slave, modes 0 to 3, MSB first, framed by CS_n. One thread.
; The chip is the slave: an external master drives SCK, MOSI and CS_n.
;
; The clock mode is chosen when the file is assembled: -D SPI_MODE=n
; (DECISIONS D-063), 0 if nothing is given. CPOL = SPI_MODE >> 1 is SCK's
; level while it idles, CPHA = SPI_MODE & 1:
;   SPI_MODE  SCK idle  sampling edge       shifting edge
;      0      low       rising  (leading)   falling (trailing)
;      1      low       falling (trailing)  rising  (leading)
;      2      high      falling (leading)   rising  (trailing)
;      3      high      rising  (trailing)  falling (leading)
; Both sides read their input at the sampling edge and change their output
; at the shifting edge. With CPHA 0 the first bit of a frame is on the lines
; before the first edge; with CPHA 1 the master puts it there at the first
; (leading) edge. This slave has its first MISO bit on the line from the
; start of the frame in every mode.
; The SPI_MODE 0 build is, word for word, the 55 words this file gave before
; it knew the other modes (the words after them are never run in that build).
;
; Pins: SCK ui3, MOSI ui4, CS_n ui5 (inputs); MISO uio0, push-pull, driven
; only while CS_n is low and tri-stated (OEF) while it is high, so the pin can
; sit on a shared bus. SCK and MOSI activity while CS_n is high is ignored.
;
; Host protocol (the inbox and outbox of the thread that runs this; start it
; at ss_init), the same in every mode:
;   outbox  every complete byte the master clocked in on MOSI, in order.
;           There are no frame markers. If the outbox is full (16 unread
;           bytes) further bytes are dropped: the thread never blocks on the
;           host.
;   inbox   reply bytes. One is taken for every byte the master clocks and is
;           shifted out on MISO while that byte is clocked. A reply byte is
;           taken from the inbox at the latest possible moment: while CS_n is
;           high for the first byte of a frame, and for the byte that follows
;           a byte once bit 0 of the current reply byte is on MISO (CPHA 0:
;           after the byte's seventh trailing edge; CPHA 1: after its eighth
;           leading edge). If the inbox is empty at that moment the filler
;           SS_FILL (0xFF) is sent instead. A filler that was staged while
;           CS_n was high is replaced by the first byte the host queues
;           before CS_n falls, so "queue the reply, then let the master clock
;           the frame" always works. A reply byte that was taken but not
;           clocked at all when CS_n rose (every frame ends with one) is not
;           lost: it is the first byte of the next frame.
;
; A byte counts once its eighth trailing edge has been seen with CS_n low
; (with CPHA 0 the eighth shifting edge, with CPHA 1 the eighth sampling
; edge). It is in the outbox 7 to 12 cycles after that edge, whether or not
; another edge follows.
; Aborted frame (CS_n rises with a partial byte): the received bits of the
; partial byte are discarded and nothing is reported in the outbox; the reply
; byte that was partly shifted out is used up; the next frame starts on a
; byte boundary with the next reply byte (or the filler).
; A master that raises CS_n in the middle of a clock pulse (after a leading
; edge, before its trailing edge) ends the frame too: the slave leaves the
; frame, releases MISO and receives the next frame whole, with the reply
; bytes in order. With CPHA 0 the bit of that pulse was sampled at its
; leading edge; if it was a byte's eighth bit the byte may or may not be
; reported. With CPHA 1 the bit was not sampled and the byte is not
; reported, with one exception. SCK and CS_n are read in different slots,
; two cycles apart; a master may raise CS_n two cycles after a byte's last
; edge, and one that raises CS_n one cycle before SCK goes back to idle can
; read exactly the same at the cycles the thread reads the pins: in those
; alignments (about one in four) the byte is reported.
;
; Timing. There are no timing constants: the slave follows the master's
; clock. Nothing here can hang on a dead master: every wait for a clock edge
; polls CS_n, so the thread leaves a frame within a few cycles of CS_n rising
; even if SCK is stuck at either level, and a master that simply stops with
; CS_n low is a (very) slow master. What the master must respect, in core
; clock cycles (20 ns at 50 MHz, 16.7 ns at 60 MHz), in every mode. The
; slave has no constant that depends on the clock (DECISIONS D-063): it
; follows the master's SCK.
;   SCK half period       >= 10   (SCK <= clk / 20: 2.5 MHz at 50 MHz,
;                                  3 MHz at 60 MHz)
;   CS_n low to the first SCK edge                 >= 20   (0.4 us)
;   last SCK edge to CS_n high                     >= 2
;   CS_n high between frames                       >= 32   (0.64 us)
;   CS_n high after a frame aborted in mid-byte    >= 48   (with less, the
;                    next frame is received whole but its first reply byte
;                    may be the filler; the reply bytes stay in order)
;   SCK at its idle level from 2 cycles after CS_n rises
; What the slave does, in every mode: MOSI is sampled 2 to 7 cycles after
; the sampling edge reaches the pad (two synchroniser cycles, up to three for
; the poll loop, two more where the byte bookkeeping runs before the edge).
; MISO changes 5 to 8 cycles after the shifting edge (two synchroniser
; cycles, up to three for the poll loop, one slot for WRC, one cycle to the
; pad), so at the minimum half period of 10 it is stable 2 cycles before the
; next sampling edge. MISO is driven at most 18 cycles after CS_n falls and
; released at most 24 cycles after CS_n rises (10 when the frame ended on a
; byte boundary and the thread was already polling; 30 when CS_n rose in the
; middle of a clock pulse).
; What limits the rate: the bit periods around a byte boundary carry the
; byte bookkeeping (fetch the next reply byte; push the received byte and
; reload), up to four extra slots between a shifting edge and the next
; sample and up to two between a sample and the next shifting edge, which
; delays that sample to 7 cycles after its edge and that MISO change to 8
; cycles after its edge; at a half period of 9 either would be too late.
;
; How one file holds four modes without conditional assembly. The frame
; loop exists twice, ss_ (CPHA 0, 36 words) and sb_ (CPHA 1, 36 words); .org
; puts the one in use right after the 19 words of idle code and the other
; behind it, where it is never run: the image is 91 words in every mode, 55
; of them in use with CPHA 0 and 63 with CPHA 1 (the sb_ loop leaves through
; the ss_ loop's eight words of exits). Within a loop the tests of SCK come in pairs,
; one BP1 and one BP0: one waits for the level after the sampling edge, the
; other for the level after the shifting edge. Each pair is written once, at
; the first of its two places, and .org exchanges the two addresses when the
; sampling edge is the falling one (SS_F). So modes 0 and 2 run the same
; instructions slot for slot with the levels of SCK exchanged, and so do
; modes 3 and 1.
;
; Registers: r0 shift register (reply bits leave at the top through RCL,
; received bits enter at the bottom; between bytes {reply[6:0], F, 0x00} with
; reply[7] already on MISO and F = 1 if the staged byte is the filler);
; r1 the next reply byte; r2 bit counter; r4 = 0x0100 (the F bit);
; r5 = {0x80, SS_FILL} (the filler with its F mark).

.equ SPI_MODE, 0
.equ SS_FILL, 0xFF
.equ SCK,  ui3
.equ MOSI, ui4
.equ CSN,  ui5
.equ MISO, uio0

.assert (SPI_MODE >= 0) & (SPI_MODE <= 3), "SPI_MODE is 0, 1, 2 or 3"
.equ SS_CPHA, SPI_MODE & 1
.equ SS_F, (SPI_MODE == 1) | (SPI_MODE == 2)     ; 1: the sampling edge is the falling one
.equ SS_WORDS, 36                                ; the CPHA 0 frame loop, ss_sel0 to its end
.equ SB_WORDS, 36                                ; the CPHA 1 frame loop, sb_sel to its end

ss_init:
        ldw   r5, 0x8000 | SS_FILL
        ldw   r4, 0x0100
        wt1   CSN               ; never join a frame that is already running
ss_fill:                        ; nothing is staged: stage the filler
        mov   r0, r5            ; {0x80, FILL}
        swap  r0                ; {FILL, 0x80}
        shl   r0                ; C = FILL[7], r0 = {FILL[6:0], F = 1, 0x00}
ss_stage:
        oef   MISO              ; deselected: off the bus
        wrc   MISO              ; MSB of the staged byte waits in the output register
ss_idle:
        tst   r0, r4            ; is the staged byte the filler?
        beq   ss_idle_real
ss_idle_fill:                   ; yes: replace it if the host queues a byte in time
        bp0   CSN, ss_sel
        popnb r0                ; r0 unchanged if the inbox is empty
        bcc   ss_idle_fill
        swap  r0
        shl   r0                ; C = byte[7], r0 = {byte[6:0], F = 0, 0x00}
        wrc   MISO
ss_idle_real:
        wt0   CSN               ; frame start
ss_sel:                         ; the frame loop of the mode starts here

; ---- CPHA 0 (modes 0 and 2): sample on the leading edge, shift on the trailing edge
        .org  ss_sel + SS_CPHA * SB_WORDS
ss_sel0:
        oen   MISO
ss_byte:
        ldi   r2, 7
ss_bit:                         ; ---- bits 7..1 of a byte: the sampling edge?
        .org  ss_bit + 5 * SS_F                 ; (the pair: here, or at ss_lo)
        bp1   SCK, ss_smp + (ss_out - ss_smp) * SS_F
        .org  ss_bit + 5 * (1 - SS_F)
        bp0   SCK, ss_out + (ss_smp - ss_out) * SS_F
        .org  ss_bit + 1
        bp0   CSN, ss_bit       ; still selected: keep polling
        bra   ss_xhi
ss_smp: rdc   MOSI
        rcl   r0                ; received bit in, next reply bit out to C
ss_lo:                          ; the shifting edge? (the other one of the pair)
        .org  ss_lo + 1
        bp0   CSN, ss_lo
        bra   ss_fill           ; CS_n rose in the middle of a clock pulse: abort
ss_out: wrc   MISO
        djnz  r2, ss_bit
        mov   r1, r5            ; seven bits done: take the next reply byte now
        popnb r1                ; {0x00, byte}, or {0x80, FILL} if the inbox is empty
        swap  r1                ; {byte, 0x00} or {FILL, 0x80}
ss_bit8:                        ; ---- bit 0: the sampling edge?
        .org  ss_bit8 + 6 * SS_F                ; (the pair: here, or at ss_lo8)
        bp1   SCK, ss_smp8 + (ss_out8 - ss_smp8) * SS_F
        .org  ss_bit8 + 6 * (1 - SS_F)
        bp0   SCK, ss_out8 + (ss_smp8 - ss_out8) * SS_F
        .org  ss_bit8 + 1
        bp0   CSN, ss_bit8
        bra   ss_x8hi
ss_smp8:
        rdc   MOSI
        rcl   r0                ; r0 = {0x00, received byte}
        shl   r1                ; C = next reply[7], r1 = {next reply[6:0], F, 0x00}
ss_lo8:                         ; the shifting edge?
        .org  ss_lo8 + 1
        bp0   CSN, ss_lo8
        bra   ss_x8lo
ss_out8:
        wrc   MISO              ; first bit of the next reply byte
        pushnb r0               ; the received byte (dropped if the outbox is full)
        mov   r0, r1
        bra   ss_byte

; ---- CS_n went high (both frame loops leave through here)
ss_xhi: oef   MISO              ; while waiting for a sampling edge in bits 7..1
        cmpi  r2, 7
        beq   ss_idle           ; no bit of this byte was sampled: the staged byte
                                ; stays staged (CPHA 0: the frame ended on a byte
                                ; boundary; CPHA 1: no clock, or one leading edge)
        bra   ss_fill           ; mid-byte: abort, the partial byte is discarded
ss_x8hi:                        ; before bit 0 was sampled: abort, but the reply
        oef   MISO              ; byte already taken for the next byte stays staged
        shl   r1                ; (off the bus first: this path is the longest)
ss_x8lo:                        ; after bit 0 was sampled. CPHA 0: SCK had not gone
        mov   r0, r1            ; back, the byte is dropped. CPHA 1: the frame ended
        bra   ss_stage          ; on a byte boundary, the byte is in the outbox.
ss_end0:
.assert ss_end0 - ss_sel0 == SS_WORDS, "SS_WORDS is not the size of the CPHA 0 frame loop"

; ---- CPHA 1 (modes 1 and 3): shift on the leading edge, sample on the trailing edge
; The waits marked "CS_n first" read CS_n before every read of SCK, so an edge
; of SCK that comes after CS_n rose is not taken for an edge of the frame.
        .org  ss_sel + (1 - SS_CPHA) * SS_WORDS
sb_sel: oen   MISO
        mov   r1, r5            ; what POPNB leaves in r1 if the inbox is empty
        ldi   r2, 7             ; (for ss_xhi, if CS_n rises before any clock)
sb_lead:                        ; the first leading edge of the frame? (CS_n first.)
        bp1   CSN, sb_xhi       ; Bit 7 of the reply is on MISO already.
        .org  sb_lead + 1 + 14 * SS_F           ; (the pair: here, or at sb_bit8 + 1)
        bp1   SCK, sb_lead + (sb_bit8 - sb_lead) * SS_F
        .org  sb_lead + 1 + 14 * (1 - SS_F)
        bp0   SCK, sb_bit8 + (sb_lead - sb_bit8) * SS_F
        .org  sb_lead + 2
sb_byte:
        ldi   r2, 7
sb_bit:                         ; ---- bits 7..1 of a byte: the sampling (trailing) edge?
        .org  sb_bit + 17 * SS_F                ; (the pair: here, or at sb_lo8)
        bp1   SCK, sb_smp + (sb_out8 - sb_smp) * SS_F
        .org  sb_bit + 17 * (1 - SS_F)
        bp0   SCK, sb_out8 + (sb_smp - sb_out8) * SS_F
        .org  sb_bit + 1
        bp0   CSN, sb_bit
sb_xhi: bra   ss_xhi            ; CS_n rose after a leading edge, or with no clock
sb_smp: rdc   MOSI
        rcl   r0                ; received bit in, next reply bit out to C
        djnz  r2, sb_lo
sb_lo7:                         ; seven bits in: the eighth leading edge? (CS_n first.)
        bp1   CSN, sb_xfill
        .org  sb_lo7 + 1 + 13 * SS_F            ; (the pair: here, or at sb_lo)
        bp1   SCK, sb_lo7 + (sb_out - sb_lo7) * SS_F
        .org  sb_lo7 + 1 + 13 * (1 - SS_F)
        bp0   SCK, sb_out + (sb_lo7 - sb_out) * SS_F
        .org  sb_lo7 + 2
        wrc   MISO              ; bit 0 of the reply byte
        popnb r1                ; it is on MISO: take the next reply byte now,
        swap  r1                ; {byte, 0x00} or {FILL, 0x80}
sb_bit8:                        ; ---- bit 0: the sampling edge? (CS_n first: a byte
        bp1   CSN, sb_x8hi      ; counts only if this edge came with CS_n low.)
        .org  sb_bit8 + 2
        rdc   MOSI
        rcl   r0                ; r0 = {0x00, received byte}
        pushnb r0               ; the byte is complete (dropped if the outbox is full)
        shl   r1                ; C = next reply[7], r1 = {next reply[6:0], F, 0x00}
sb_lo8:                         ; the leading edge of the next byte?
        .org  sb_lo8 + 1
        bp0   CSN, sb_lo8
        bra   ss_x8lo           ; no: the frame ended on a byte boundary
sb_lo:                          ; bits 6..1: the next leading edge?
        .org  sb_lo + 1
        bp0   CSN, sb_lo
sb_xfill:
        bra   ss_xhi            ; CS_n rose with a partial byte: abort (off the bus first)
sb_out: wrc   MISO
        bra   sb_bit
sb_out8:
        wrc   MISO              ; first bit of the next reply byte
        mov   r0, r1
        mov   r1, r5
        bra   sb_byte
sb_x8hi:
        bra   ss_x8hi           ; CS_n rose before bit 0 was sampled
sb_end:
.assert sb_end - sb_sel == SB_WORDS, "SB_WORDS is not the size of the CPHA 1 frame loop"
.assert (sb_bit8 - sb_lead == 14) & (sb_lo8 - sb_bit == 17) & (sb_lo - sb_lo7 == 14), "a pair of SCK tests is not where its .org puts it"
