# Task R2-12: `sitor_b`, a SITOR-B (NAVTEX) station

Write `sitor_b.s`: a half-duplex station of the FEC broadcast mode ("collective
B-mode") of ITU-R M.625-4, the mode NAVTEX uses (KR12.23). It sends the host's
text on one pin and receives another station's transmissions on another pin.
Ids KR12.n are the facts; "sheet" marks a choice of this sheet that the source
leaves open.

## Pins, clock, host
- **uo5** (21): transmit line. **uo6** (22): 1 while the receiver is phased (KR12.11). **ui3** (11): receive line.
  A modem and radio outside the chip make the two tones: 1 = Y (lower frequency), 0 = B (KR12.4, KR12.5). In
  stand-by a line is 0 (sheet); the recording starts at reset with all three 0.
- 100 Bd: 10 ms a bit, 70 ms a signal of 7 bits (KR12.1).
- `.equ CLK_HZ, 60000000`, all timing from `CLK_HZ`. It must assemble with `keyerasm -D CLK_HZ=60000000` and
  `=50000000`, and `--check-timing` there and without -D exits 0 with no LATE, UNBOUNDED or LIMIT line, even a
  waived one (waived WAITS lines are allowed; the lower clocks are not judged by `--check-timing`). The protocol
  is slow, so whole messages are judged with `CLK_HZ` = 40000, 30000 and 20000 (400, 300, 200 cycles a bit; the
  wire timing stays real) and only the first bits at 60 and 50 MHz.
- One tile, both threads allowed, the host starts thread 0 only. At most 256 words if it fits, up to 512 (tile 0).
- **Host to thread 0's inbox:** 0x00 to 0x1F = one ITA2 character (bit 0 of the byte is ITA2 bit position 1; stop
  polarity Z = 1, KR12.7), 0xFF = end of the message. The judge sends no other byte and no empty message.
- **To the host:** received characters as the same bytes 0x00 to 0x1F, and 0x80 for an error character (sheet). Use
  either thread's outbox, always the same one. The host empties it all the time. Nothing else goes to an outbox.
- The judge never sends on ui3 while uo5 is sending, nor gives you bytes to send while you receive.

## The code (KR12.3, KR12.4, KR12.6, KR12.8)
Bit position 1 goes first. ITA2 byte in hex, name, transmitted signal:
```
00 NUL  YBYBYBB   08 CR   YYYBBBB   10 T    YYBYBBB   18 O    BYYYBBB
01 E    YBBYBYB   09 D    BBYYBYB   11 Z    BBYYYBB   19 B    YBYYBBB
02 LF   YYBBYBB   0A R    BYBYBYB   12 L    BYBYYBB   1A G    BYBYBBY
03 A    BBBYYYB   0B J    BBBYBYY   13 W    BBBYYBY   1B FIGS YBBYBBY
04 SP   YYBBBYB   0C N    BYYBBYB   14 H    BYYBYBB   1C M    BYYBBBY
05 S    BBYBYYB   0D F    BBYBBYY   15 Y    BBYBYBY   1D X    YBYBBBY
06 I    BYBBYYB   0E C    BYBBBYY   16 P    BYBBYBY   1E V    YYBBBBY
07 U    YBBBYYB   0F K    YBBBBYY   17 Q    YBBBYBY   1F LTRS YBYBBYB
```
Service signals: phasing signal 1 (PS1), the same as idle alpha: BBBBYYY;
phasing signal 2 (PS2): YBBYYBB; idle beta BBYYBBY (never sent here). Every
signal has 4 B and 3 Y; any other ratio is "mutilated". A regularity of the table
(checked): for all but 00 01 02 04 08 10 1F, bits 2 to 6 are the five ITA2 bits
with Z as B and A as Y; bits 1 and 7 make up the ratio.

## Sending
1. Signals follow each other without a gap, in DX and RX places in turn, DX first. Each signal is sent in a DX
   place and again (RX) five places later, four other signals between (KR12.9). Example (dots: other signals):
   `M . E . S M S E A S G S E A . G . E`
2. A PS2 in DX is repeated as PS1 in RX. The first two RX places are PS1.
3. The first byte in the inbox starts a transmission within 100 ms (sheet): 16 to 18 pairs PS2 (DX), PS1 (RX)
   (KR12.10; the 18 is the sheet's), then CR, LF in DX, made by you (KR12.12), then the host's characters. The
   line rises with the first bit: `1001100 0000111 1001100 ...`.
4. Inbox empty and no 0xFF yet: a break. Send PS2 in DX (PS1 in RX) until a byte comes (KR12.13); its DX signal
   starts within 420 ms of the byte (sheet). No CR LF after a break.
5. With bytes waiting, put in a break of exactly four PS2 when due: at most 96 other DX signals (CR LF counted)
   between runs of four or more PS2, counted from the first phasing (KR12.14), and not after fewer than 64
   (sheet).
6. 0xFF: right after the last character (or a break due just there) send alpha in DX; the RX places still carry
   the last two characters, then alpha. From the first DX alpha to the end 29 to 35 whole signals (at least 2 s,
   KR12.19; the 35 is the sheet's). Then the line is 0 for at least 140 ms, and if bytes are waiting the next
   transmission starts within 1 s, with its own phasing (sheet).
7. Edges: with the first rise at t = 0, every edge of the transmission is within 8 core cycles + 30 ppm of t of
   a multiple of 10 ms, at every clock (KR12.2).

## Receiving
1. The other station keeps rule 1 to 6 (a message may start with LF alone; you may hear only a part), with a bit
   clock up to 60 ppm off yours. Its bit phase is arbitrary. You may join in the middle of a signal, or after
   other bits with another bit phase (one bit may then be 6 ms): follow the edges.
2. **Phasing** (KR12.11): four successive signals 2-1-2-1 or 1-2-1-2, all without error, at any bit position,
   phase the receiver; PS2 marks the DX places. uo6 rises not before the last bit of the fourth and at most 70
   ms after its end (210 ms if other bits came before, sheet). A break heard after a late join has exactly one
   such group. Without it: print nothing, uo6 stays 0.
3. **Combining** (KR12.16, KR12.17), at each RX place, with the DX signal five places before: one copy good: use
   it. Both good and equal: use it. Both good but different, or both mutilated (in a break too): 0x80. PS2 with
   PS1 is a break and gives nothing; nor does a PS1, PS2 or alpha that is used.
4. Print nothing, not even 0x80, until the first CR or LF comes out of the combining; print that and all that
   follows (KR12.15). A byte reaches the outbox at most 70 ms after the end of its RX signal (sheet).
5. **End** (KR12.20): two DX places in a row with a good alpha (a mutilated one between starts the count again).
   The RX places after them still bring the last characters. uo6 falls 210 to 560 ms after the end of the second
   alpha (560: sheet; three signals counted from a mid-bit sample are 5 ms short). Then you are in stand-by,
   ready for the next phasing; the rest of the alphas are nothing.
6. **Loss** (KR12.18; the numbers are the sheet's): when 8 or more of 16 successive signals (DX and RX) after
   the phasing are mutilated, go to stand-by: uo6 falls, nothing more is printed. A sliding window or fixed
   blocks of 16 may be used; uo6 falls at most 70 ms after the end of the block. After a total loss uo6 falls 8
   to 23 signals later, never before the eighth mutilated one; error characters printed until then are right.
   Damage in other tests is at most 7 in any 16. A selective call for another station (after the phasing every
   signal inverted, 4 Y) ends this way too (KR12.21).

Worked example, Figure 10 (KR12.22), as the receiver hears it: DX places: 16 x PS2, CR LF M E S S A G
E, PS2 PS2 PS2, M E S S A G E, alpha ...; the second M is lost in both copies and the DX copies of the E S S
after it: the host gets `08 02 1C 01 05 05 03 1A 01 80 01 05 05 03 1A 01`.

## What the judge does
- Reads uo5 from its edges alone and checks every rule of "Sending": messages of 1 to 230 random characters, all
  32 codes, several queued, one with a pause of the host. At 60 and 50 MHz the first 11 bits.
- Plays transmissions on ui3 (1 to 232 characters, breaks, late joins, damaged signals, a lost signal, a
  selective call), one after the other with over 1 s between, and checks the bytes and uo6. At 60 and 50 MHz the
  phasing only.
- Both ways in one run. A run lasts until the last transmission is over (at most about 50 s of line time); on
  the RTL one short message each way at `CLK_HZ` = 20000 in under 170,000 cycles, sent first, then received.
  There only three pairs come before the CR LF, and the bytes to send are in the inbox at reset.
