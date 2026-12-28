# R2-5 `irig_b`: IRIG-B time code, generator and reader

Write `irig_b.s`: a **time code generator** and, at the same time, a **time code reader**, for IRIG
format B004: pulse width code on a logic level, with BCD time of year, BCD year, control functions (CF)
and straight binary seconds (SBS). Source: RCC 200-16 (August 2016); its facts carry ids `KR5.n`. Rules
marked (task) are this sheet's own, because the source says nothing there. The code is one-way: nobody
answers a frame, and it has no checksum (KR5.15).

## Pins
| Pin | Name | Use |
|---|---|---|
| uo5 (21) | TX | the generated code. Low at reset and until the first pulse; no other edges |
| ui3 (11) | RX | the code to read; low when idle. Not related to TX in time, rate or content |
| uo6 (22) | LOCK | high while the reader is in step (below). Low at reset |

High is the pulse (KR5.14). Line drivers and receivers outside the chip make the levels.

## The code
- One pulse every 10 ms, timed from leading edge to leading edge (KR5.2). A 0 is high for 2 ms, a 1 for
  5 ms (KR5.4), a marker for 8 ms (KR5.5); then the line is low until the next leading edge.
- A frame is 100 pulses, index counts 0 to 99, one second. Count 0 is the marker Pr; its leading edge is
  the second the frame names. Counts 9, 19, ... 89 are the markers P1 to P9, count 99 is the marker P0.
  So two markers in a row, P0 then Pr, show where a frame starts (KR5.1).
- Bits go least significant first. Counts not listed are index markers, always 2 ms (KR5.6 to KR5.8):

| Counts | Holds | Counts | Holds |
|---|---|---|---|
| 1-4, 6-8 | seconds: units, tens | 50-53, 55-58 | year 00-99: units, tens |
| 10-13, 15-17 | minutes: units, tens | 60-68 | CF bits 1 to 9 |
| 20-23, 25-26 | hours: units, tens | 70-78 | CF bits 10 to 18 |
| 30-33, 35-38, 40-41 | day of year 1-366: units, tens, hundreds | 80-88, 90-97 | SBS bits 0 to 8, 9 to 16 |

SBS is the second of the day, 0 to 86399, in binary. Index markers: 5, 14, 18, 24, 27, 28, 34, 42-48, 54, 98.

Worked frame, figure 5-2 (KR5.13): day 173 of year 03, 21:18:42, CF all 0, SBS 76722. Counts 0 to 99:

    P01000001P 000101000P 100000100P 110001110P 100000000P
    110000000P 000000000P 000000000P 010011011P 101010010P

## The 12-byte record (task), used for the setting and for what is read

| Byte | Content | Byte | Content |
|---|---|---|---|
| 0 | seconds, BCD (tens in bits 6:4) | 6 | CF 1 to 8 (CF 1 in bit 0) |
| 1 | minutes, BCD | 7 | CF 9 to 16 (CF 9 in bit 0) |
| 2 | hours, BCD | 8 | CF 17, 18 in bits 0, 1; the rest 0 |
| 3 | day of year, tens and units, BCD | 9 | SBS bits 0 to 7 |
| 4 | day of year, hundreds (0 to 3) | 10 | SBS bits 8 to 15 |
| 5 | year, BCD | 11 | SBS bit 16 in bit 0; the rest 0 |

The worked frame is `42 18 21 73 01 03 00 00 00 b2 2b 01` (hex).

## Generator
1. The host puts one record, the setting, into thread 0's inbox: at once after reset or later, one byte
   every 64 cycles, sometimes with a pause of up to 150 ms in the middle. TX stays low until all 12 bytes
   are there, and for ever if none come.
2. The first pulse, a P0, starts within 20 ms after the 12th byte is in the inbox (task). Pr follows
   10 ms later, and its frame carries the setting. Then frame follows frame without a gap, each one second on.
3. The firmware counts (KR5.9, KR5.10): seconds, minutes, hours; after 23:59:59 the time and the SBS go to
   0 and the day goes on; after day 365, or 366 in a leap year, comes day 1 of the next year. Years 00 to 99
   are 2000 to 2099: a year divisible by 4 is a leap year. No run passes the end of year 99, and there
   are no leap seconds. The setting's SBS always fits its time.
4. The host may change the CF bits (KR5.11): 3 bytes, laid out as bytes 6 to 8, into thread 0's inbox. All
   three arrive between 100 and 600 ms after a frame's Pr, at most one such change in a frame. That frame
   keeps its old bits; the next one and all later ones carry the new. No other bytes are sent.

## Reader
1. The line's first edge comes at least 10 ms after reset. The code may start anywhere in a frame.
2. The sender's rate is within 0.1 % of nominal and each width within 0.3 ms of 2, 5 or 8 ms (task).
3. It may be any of the formats B000 to B007 (KR5.3): words a format leaves out are 2 ms pulses (KR5.8), so
   they read as 0. Report the bits as they stand; do not compare SBS with the time.
4. Two markers in a row always start a frame, the second at count 0, whatever came before (with three in
   a row it is the last). Nothing else does. A frame is good when its pulses, counted from there, are
   markers at counts 0, 9, 19, ... 99 and at no other count.
5. A good frame gives its record: 12 bytes in an outbox, thread 0's or thread 1's, but the same one for all
   records and the other one empty. All 12 come after the leading edge of the frame's P0 (count 99) and
   within 20 ms after its trailing edge, whether or not more pulses follow (task).
6. A frame with a wrong pulse gives no byte at all. The judge replaces a marker by a 0 or a 1, or a bit or
   index marker by a marker; leaves a pulse out (never P0); or stops the line after some pulse for 250 ms
   and starts again with P0 and Pr. After a good frame the next pulse is count 0 of the next one, so a Pr
   that is no marker is a wrong pulse too. If the P0 of a frame is wrong, the next frame has no pair at its
   start and gives no record either.
7. LOCK (task) is low until the first good frame, goes high with a good frame in the same time window as its
   record, and stays high until a wrong pulse. It goes low within 20 ms after the trailing edge of the first
   pulse that breaks rule 4 by its count, and not before the line first differs from a good one (a missing
   pulse may be noticed early by time, or later by count). It changes at no other time.
8. Faults on RX must not disturb TX.

## Timing of TX
- Every leading edge is within 200 ns of the 10 ms grid that starts at the first leading edge, and
  successive leading edges are 10 ms apart within 200 ns (KR5.12). At clocks where 200 ns is less than 4
  cycles the limit is 4 cycles.
- Every width is within 0.1 ms of 2, 5 or 8 ms (task).

## Clocks and rules for the file
- `.equ CLK_HZ, 60000000`, all timing derived from `CLK_HZ`. A frame lasts a second, so the judge uses
  five clocks: 60 and 50 MHz (`fits`, and 135 ms of both lines), 10 MHz (one whole frame each way; 8 ms is
  80000 cycles there), and **120 kHz and 100 kHz** for all the rest, with the times in ms unchanged. At
  100 kHz a millisecond is 100 cycles, 50 slots of a thread, and a host byte takes 0.64 ms.
- It must assemble with `keyerasm -D CLK_HZ=n` for n = 60000000, 50000000, 10000000, 120000 and 100000.
  `--check-timing` (60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line, even a waived one;
  waived WAITS lines are allowed.
- One tile, both threads allowed; the host starts thread 0 only. At most 256 words if it fits (then it runs
  on any tile), up to 512 allowed (tile 0 only).
- Runs last 0.1 to 6.2 s of line time. A recording starts at reset, when `uo` pins are 0 and `uio` pins are
  inputs with pull-ups. The host empties the outboxes at once. The RTL run is 1.045 s at 120 kHz with the
  setting in the inbox before the start; one record comes, and there the outbox may stay unread.
- The judge decodes TX from its edges and compares every frame with the time due, measures the limits
  above, and compares records and LOCK with what its sender sent. In most runs both lines are busy.
