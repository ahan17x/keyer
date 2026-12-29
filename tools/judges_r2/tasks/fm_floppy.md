# R2-36 `fm_floppy`: the controller of an FM diskette (IBM 3740 format, ECMA-54)

Keyer is the **diskette controller**. The host names a sector; Keyer finds it in the drive's raw
read pulses, checks its identifier, and then reads its data to the host or writes a new Data
Block onto the turning disk. The judge plays the host and the drive. Write `fm_floppy.s`.
Ids (KR36.n) name the source rows; "judge's limit" marks a number that is this sheet's own.

## 1. Pins (all active high)

| pin | name | direction | meaning |
|---|---|---|---|
| ui3 (11) | READ DATA | in | a pulse of 150 to 250 ns; its rising edge is one flux transition, clocks and data together (KR36.20, KR36.26) |
| ui4 (12) | INDEX | in | one pulse of 1.2 to 2.2 ms each revolution (KR36.27) |
| uo5 (21) | WRITE DATA | out | one pulse a flux transition; the rising edge counts (KR36.24) |
| uo6 (22) | WRITE GATE | out | 1 while writing (KR36.23) |

The drive's cable is active low with open collector drivers; inverting buffers outside the chip
stand between. The motor runs, the head is loaded and on the track.

## 2. The recording
- **Bit cell** 4 us (250 kbit/s, KR36.3). Each cell starts with a **clock** transition. A
  ONE has a **data** transition in the middle of the cell, a ZERO has none (KR36.1).
- Bytes go most significant bit first (KR36.7).
- **Marks** are bytes with the clocks of their third, fourth and fifth recorded bits (B6, B5,
  B4) left out: clock byte C7 where every other byte has FF (KR36.9). `FE*` Sector
  Identifier, `FB*` and `F8*` Data Block. `FC*` (Index Gap; clock byte D7, KR36.8) is not
  for you. The same data bytes with all clocks are no marks; the judge's data holds them.
- **EDC**: CRC with x^16 + x^12 + x^5 + 1, register preset to FFFF, most significant bit
  first, no final inversion, high byte first, from the mark byte on. Run over data and EDC
  it ends at 0 (KR36.10, KR36.11). Codewords (KR36.25, secondary source): `FE 00 00 00 01`
  gives `F1 D3`; `FB` and 256 times `E5` gives `A4 0C`; "123456789" gives `29 B1`.
- **Track** (KR36.12 to KR36.16): INDEX rises; 40 FF, 6 x 00, FC*, 26 FF; then each sector:

| Sector Identifier | gap | Data Block | gap |
|---|---|---|---|
| 6 x 00, FE*, T, 00, S, 00, EDC EDC | 11 x FF | 6 x 00, FB* or F8*, 128 bytes, EDC EDC | 27 x FF |

  then FF up to the next INDEX. T is 0 to 76, S 1 to 26, in any order (KR36.34). To keep
  runs short the judge's disk has 1 to 5 sectors a revolution, not 26, so its revolutions
  are shorter than 166.67 ms: count INDEX pulses, not time.

## 3. What READ DATA looks like
- Rising edges next to each other are **1.80 to 2.50 us** apart (clock to data, data to clock)
  or **3.10 to 4.30 us** (a full cell with nothing between). This holds speed errors up to 3 %
  (KR36.4), peak shift of 0.3 us towards the longer side, and jitter. It is narrower than the
  source's 45 to 70 % and 60 to 110 % of a cell (KR36.6), which overlap.
- **Write splices** (KR36.18): blocks were rewritten after formatting. In the 11 byte gap and in
  the 27 byte gap one spacing may be anything from 0.9 to 6.1 us, and after it the cells
  have another phase. A Data Block's first 00 begins 10 to 12 bytes after its identifier, and
  its cell length may differ from the identifier's (KR36.19). The six 00 bytes are whole.
- The recording may start anywhere, also inside a Data Field. READ DATA is 0 while WRITE
  GATE is 1, and comes back at whatever place of the track is then under the head.

## 4. Commands: thread 0's inbox; replies: thread 0's outbox

**READ** `01 T S`. Reply: the Data Mark (`FB` or `F8`), the 128 data bytes as read, and a
status: `00`, or `01` if the block's EDC is wrong (KR36.31).

**WRITE** `02 T S M n d1 ... dn`. M is `FB` or `F8`, n is 0 to 128; the rest of the 128 bytes is
filled with 00 (KR36.15). Reply: `00` after WRITE GATE has fallen.

**Not found.** Both answer the single byte `10` if the sector is not found: after the third
rising edge of INDEX since the command was taken from the inbox, and before the fourth (two
whole revolutions, KR36.28). An INDEX that is already 1 then does not count. A WRITE still
takes its n bytes from the inbox, and WRITE GATE stays 0.

Rules for both:
- An identifier counts only if T and S match **and its EDC is right** (KR36.17, KR36.28). The judge sends
  identifiers damaged into the wanted one, and the wanted one damaged in one revolution and good in
  the next: go on searching, write nothing. The second and fourth address bytes are always 00 here.
- READ: if the next mark after the identifier is another `FE*`, the sector has no Data Block:
  go on searching, starting with that identifier (KR36.32).
- Status: at most 100 us after the last EDC cell (READ) or the fall of WRITE GATE (WRITE) (judge's limits).
- The next command may already wait in the inbox, and the sector it names may be the next one
  on the track: it must be served from there, not a revolution later.

**The written block** (KR36.14, KR36.29, KR36.30): 6 x 00, M*, 128 bytes, EDC EDC, then 1 to 4
bytes FF (at least one whole; the last may be cut short). Nothing else while WRITE GATE is 1.

| limit | value |
|---|---|
| end of the identifier's last EDC cell to the first pulse (the clock of the first 00) | 352 us +- 32 us, 11 bytes +- 1 (KR36.29; the tolerance is the judge's) |
| WRITE GATE rises before the first pulse by | 0 to 4.00 us (KR36.22) |
| clock to data, data to clock | 2.00 us +- 10 ns (KR36.21) |
| neighbouring pulses with an empty place between | 4.00 us +- 20 ns (KR36.21) |
| pulse width | 150 to 1100 ns (KR36.21) |
| WRITE GATE falls | after the last pulse has ended, at most 8 us after its rising edge (judge's limit) |

10 ns is less than a clock cycle: every pulse must sit exactly on a grid of CLK_HZ / 500000 cycles.

## 5. The runs
At reset `uo` pins are 0 and both inputs are 0. READ DATA pulses start at once; the first identifier a
command needs begins at least 90 us after reset. The host queues all commands of a run from the
start, one byte every 64 cycles while the inbox has room. A run holds 1 to 6 commands and lasts until
the last reply, plus 1 ms in which nothing more may come (at most about 67 ms). The judge decodes
WRITE DATA from the edges alone, compares it and the replies with what was sent, and in some runs
has a written sector read back a revolution later.

One more run is made at **`CLK_HZ` = 30000000**, wire timing unchanged (for the RTL simulation): a WRITE
with n = 11, its 16 bytes in the inbox beforehand, the identifier about 90 us after the start.

## 6. Rules for the file
- `.equ CLK_HZ, 60000000`, all timing derived from `CLK_HZ`; it assembles with `keyerasm -D CLK_HZ=60000000`,
  `=50000000` and `=30000000`.
- `keyerasm --check-timing` (no -D, and at 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line,
  even a waived one. Waived WAITS lines are allowed.
- One tile, both threads allowed; the host starts thread 0 only. Thread 1's FIFOs stay unused.
- At most 256 words if it fits (then it runs on any tile); up to 512 are allowed (tile 0 only).
