# Task R2-37 `ltc`: EBU longitudinal time code, generator and reader

Write `ltc.s` for Keyer. Source: EBU Tech 3097-E part A (25 pictures/s, 2000 bit/s), confirmed by
Rec. ITU-R BR.780-2. The KR37.n are fact ids. Two halves run at the same time and do not depend on each other:

- **Generator**: from messages in thread 0's inbox, makes time code on **uo5 (pin 21)**.
- **Reader**: reads another generator's time code on **ui3 (pin 11)** and reports each word in an outbox.

Both pins are logic levels. The shaped audio-like signal (40 to 65 us edges, 0.5 to 4.5 V p-p, KR37.17) is made
and squared up by circuits outside the chip.

## The code

- Bi-phase mark (KR37.1): the line changes level at the start of every bit cell. A 1 changes it once more in the
  middle of the cell, a 0 does not. Only transitions carry data; either polarity is right (KR37.15).
- 2000 bit/s: a cell is 500 us, the middle 250 us after its start (KR37.3, KR37.12).
- A word is 80 bits, sent from bit 0 to bit 79, one word a picture (40 ms) (KR37.4). In every field the
  lower-numbered bit has the lower weight (KR37.5, KR37.16).

| bits | content | bits | content |
|---|---|---|---|
| 0-3 | pictures, units | 40-42 | minutes, tens |
| 4-7 | binary group 1 | 43 | flag, 0 (KR37.6) |
| 8-9 | pictures, tens | 44-47 | binary group 6 |
| 10 | 0 (KR37.10) | 48-51 | hours, units |
| 11 | colour-lock flag (KR37.6) | 52-55 | binary group 7 |
| 12-15 | binary group 2 | 56-57 | hours, tens |
| 16-19 | seconds, units | 58 | 0 (KR37.10) |
| 20-23 | binary group 3 | 59 | phase correction |
| 24-26 | seconds, tens | 60-63 | binary group 8 |
| 27 | character flag (KR37.6) | 64-65 | sync word: 0 0 (KR37.8) |
| 28-31 | binary group 4 | 66-77 | sync word: twelve 1s |
| 32-35 | minutes, units | 78 | sync word: 0 |
| 36-39 | binary group 5 | 79 | sync word: 1 |

- **Bit 59** (KR37.9): 1 if bits 0 to 63 without bit 59 hold an odd number of zeros, else 0. The whole word then
  has an even number of zeros, and every word starts with a transition in the same direction.
- The time counts pictures 0 to 24, seconds and minutes 0 to 59, hours 0 to 23; 23:59:59:24 is followed by
  00:00:00:00 (KR37.11).

## Generator: the host's message (thread 0's inbox)

`N, pp, ss, mm, hh`, then 4 user bytes for each of the N words (N = 1 to 255).

- `pp ss mm hh`: the first word's time in BCD, tens in bits 7:4. The flags sit where the word has them:
  `pp` bit 7 = bit 11, `ss` bit 7 = bit 27; these two go into all N words. `pp` bit 6, `mm` bit 7 and `hh` bits 7:6
  are always 0. So the low digit of `pp` is bits 0-3, the high one bits 8-11, and so on.
- User byte k (k = 0 to 3) of a word: bits 3:0 are binary group 2k+1, bits 7:4 binary group 2k+2.
- Word n carries the first time plus n pictures and its own 4 user bytes. The firmware works out bit 59.
- The host sends a message's bytes 64 clocks apart as long as the inbox has room, so user bytes are always there
  in time. Several messages may be queued one after the other; others arrive while the generator is idle.

Rules for uo5 (it is 0 at reset):

1. No transition before the first word. A run's first transition starts bit 0 of a message's first word.
2. The N words of a message follow without a gap: bit 0 of the next word starts where bit 79 ends.
3. Every cell lasts 500 us +- 2.5 us (KR37.13); a middle transition comes 250 us +- 2.5 us after its cell's start
   (KR37.14); a word, start to start, lasts 40 ms +- 2.5 us (this sheet's figure: a word lasts one picture, KR37.4).
4. After the last word there may be one more transition, at the end of bit 79 (same limits), or none. Then the
   line is still for at least 2 ms, counted from its last transition, before the next message.
5. A message starts at most 10 ms after the later of: its first 9 bytes are in the inbox; the last transition of
   the message before it.

## Reader

What comes in on ui3:

- The line rests at either level for at least 2 ms after reset. Then words follow each other without a gap;
  between stretches it rests for 2 ms or more. A stretch's last word is always closed by the transition at its end.
- Every timing error the source allows: a cell lasts 497.5 to 502.5 us, a middle transition comes 247.5 to 252.5 us
  after its start. So two transitions are 245 to 255 us or 497.5 to 502.5 us apart, or 990 us or more: a **break**.
- After a break or a rest the first transition is either the start of a whole word, or somewhere inside a word:
  then it may be a cell's start or the middle of a 1, and at least one 0 comes before that word ends. A whole
  interval (about 500 us) is always one 0 cell and shows where cells start.

What to report: when a sync word (bits 64-79 exactly) has arrived and at least 80 cells came since the last break
and since the end of the last sync word, that is one word. Push 9 bytes:

- bytes 0 to 7: bits 0 to 63 as received, 8 a byte, bit 0 first, the lower-numbered bit in the lower position;
- byte 8: 0x00 if the word's 80 bits hold an even number of zeros, 0x01 if odd (KR37.9: it was damaged).

Nothing is pushed for anything else: the end of a word the line was joined in, a word with a wrong sync bit, with
a break in it, or with cells missing. The next whole word is reported again. All 9 bytes are in the outbox at most
2 ms after the word's end, none before its last transition (the middle of bit 79). All reports come from one
thread's outbox, either one; the other stays empty. The host empties both all the time.

## Worked examples

- KR37.2: 1 0 1 1 0 1 1 0 from a low line gives, per half cell, HL HH LH LH LL HL HL HH.
- KR37.18, a drawn word of BR.780-2 (23:59:59, picture 29, a number the host never sends), bits 0 to 79:
  `10011001 01000111 10011000 10110011 10010100 10100111 11001110 01000001 00111111 11111101`.
  The reader reports `99 e2 19 cd 29 e5 73 82 00`.
- Message `02 a4 d9 59 23 4b 65 79 21 ff 00 a5 3c` (2 words from 23:59:59:24, both flags set). A reader would
  report the words sent as `b4 4a 59 6d 99 75 13 2a 00` and `f0 f8 00 08 50 a0 c0 38 00` (bit 59 is 1 in both).

## Rules for the file

- `ltc.s`; `.equ CLK_HZ, 60000000` and all timing derived from `CLK_HZ`. It must assemble with `keyerasm`
  `-D CLK_HZ=60000000`, `=50000000` and `=1000000`. `--check-timing` (no -D, 60 and 50 MHz) exits 0 with no
  LATE, UNBOUNDED or LIMIT line, not even a waived one (waived WAITS lines are allowed).
- One tile. The host starts thread 0 at address 0; thread 1 is stopped with PC = 0 until thread 0 starts it. At most
  256 words if it fits (then it runs on any tile), up to 512 allowed (tile 0 only).
- The judge runs it at 60 and 50 MHz for 2 words each way (100 ms), and at **1 MHz** for everything long (up to 255
  words, 10.2 s) and for the RTL run. The wire timing is the same at 1 MHz: a cell is 500 clocks, 2.5 us is 2 clocks,
  one slot. So put each transition straight after its `WAITD`. The RTL host takes up to 2000 clocks a byte.
- Every run goes on for at least 5 ms after the last word is due.
- What the judge does: decodes uo5 from its transitions alone and compares every bit; measures rules 1 to 5; plays
  ui3 with random words, joins, both polarities and all limits; damages words (one wrong bit, each wrong sync bit,
  drop-outs, a lost transition, missing cells) and compares every byte of the outbox and when it came.
