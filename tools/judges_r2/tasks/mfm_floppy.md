# Task: `mfm_floppy`, the disk controller of an MFM floppy drive (ECMA-70)

Write `mfm_floppy.s`. Keyer is the controller between a host and one 5.25 inch
drive (300 rpm, MFM, 250 kbit/s; IBM System 34 style sectors). On READ it finds a
sector on the drive's read data and returns its content and verdict. On WRITE
it finds the sector's identifier and writes a new Data Block behind it. The judge
plays the disk. Ids in brackets are rows of the judge writer's fact list.

## Pins (1 = active on all four)
| Pin | Dir | Signal |
|---|---|---|
| ui3 (11) | in | RDATA: one pulse, 0.5 to 1.5 us, per flux transition read; the rising edge is the transition [KR3.23] |
| ui4 (12) | in | INDEX: 1 for 2 to 5.5 ms once a turn, 200 ms apart [KR3.25] |
| uo5 (21) | out | WDATA: one pulse, 0.10 to 2.5 us, per transition to write; the rising edge counts [KR3.21] |
| uo6 (22) | out | WGATE: 1 while writing |

The drive's own lines are active low [KR3.29]; inverting buffers outside the chip
make them, so reset (uo = 0) writes nothing. The drive amplifier, the head and the
flux are outside too. Motor, step and side select are left to the host.

## Line code: 8 cells a byte, most significant bit first [KR3.8]
- The bit cell is 4 us [KR3.2, KR3.3, KR3.31]. A ONE has a transition at the
  centre of its cell [KR3.5]; two ZEROs in a row have one at the boundary between
  them [KR3.6]; nothing else. So transitions are 4, 6 or 8 us apart. Example:
  bits 1 1 0 0 1 0 1 give 4, 6, 6, 8 us.
- (A1)* is byte A1 without the transition between its 5th and 6th bit [KR3.9].
  It is the only byte that breaks the rule. As half cells (boundary, centre, a 1
  is a transition), after a 0 bit: `(A1)*` = 4489 hex, ordinary A1 = 44A9,
  00 = AAAA, 4E = 9254; after a 1 bit: FE = 5554, FB = 5545.
- EDC: 16-bit register, x^16+x^12+x^5+1, set to FFFF, bits in line order, high
  byte sent first, not inverted; run over data and EDC it ends at 0000 [KR3.12,
  KR3.13]. It covers the three (A1)* bytes (as A1) and all up to it [KR3.14].
  Examples (computed; the source prints none): A1 A1 A1 FE 05 01 03 02 gives 27 78;
  A1 A1 A1 FB "Keyer" and 251 bytes 00 gives A9 6E; A1 A1 A1 FB and 512 bytes 00
  gives DA 6E.

## The track [KR3.10, KR3.11, KR3.17]
Gap bytes 4E, then for each sector:
| Identifier: 12 x 00, 3 x (A1)*, FE, C, H, S, N, EDC (2) | gap: 22 x 4E | Data Block: 12 x 00, 3 x (A1)*, mark, data, EDC (2) | gap: 4E, 54 bytes (N = 1) or 80 (N = 2) |
|---|---|---|---|
- C cylinder 0 to 39, H side 0 or 1, S sector, N = 1: 256 data bytes, N = 2: 512.
  No other N. Mark FB, or F8 (N = 1 only) [KR3.16].
- Sectors stand in any order [KR3.20]. Data can hold any bytes, also ordinary A1 A1 A1
  FE ... that looks like an identifier but for the clock: it is not one.

## Host interface: thread 0's inbox and thread 0's outbox
The host sends all commands of a run back to back from the start, one byte every
64 clocks while the inbox has room. Do them in order. It takes answers at once.
- READ: `01 C H S N`. Answer: the mark as found (FB or F8), the 128 << N data bytes,
  then a status byte: `00` EDC right, `01` EDC wrong (the data are still sent).
- WRITE: `02 C H S N mark lo hi`, then lo + 256 hi data bytes (0 to 128 << N).
  Positions the data do not fill are written 00 [KR3.15]. Answer: `00`, after WGATE is 0.
- Not found: if a second rising edge of INDEX comes since this command was begun and no
  matching identifier has, the answer is the one byte `02` [KR3.27]. (INDEX may still
  be 1 from an earlier edge when a command begins; that is not a new edge.) After a
  WRITE that was not found, take its data bytes from the inbox and drop them.
- An identifier matches if C, H, S and N all equal the command's and its EDC is right.
  Any other, also one with a wrong EDC [KR3.28], is passed over with the Data Block
  behind it: not returned, never written behind. The search goes on.
- The status byte comes at most 1 ms after the end of the Data Block's EDC (READ), after
  WGATE falls (WRITE), and at most 2 ms after the second INDEX edge (not found); never before.

## What RDATA does
- It is 0 at reset, pulses from about 20 us on, and starts somewhere in a gap. The first
  (A1)* comes at least 400 us after the start, and at least 1.4 ms after the end
  of the Data Block that the previous command read or wrote.
- The average cell over a sector is within 3.5 % of 4 us [KR3.4], with a slow ripple (5 ms)
  of up to 1.5 % on top [KR3.26]. Each transition is displaced by up to 220 ns either
  way. That is about the largest shift that keeps every spacing inside the source's windows (80 to
  120 %, 130 to 165 %, 185 to 225 % of the average of the last 8 cells [KR3.7]). So spacings
  are 3.35 to 4.65, 5.25 to 6.75 and 7.15 to 8.85 us: they never overlap.
- Data Blocks were written later than identifiers, at another speed. In the gaps around them there is
  a splice [KR3.18]: rate and cell phase jump and one spacing may be anything from 3 to 12 us.
  There are always 12 x 00 between a splice and the next (A1)*.
- While WGATE is 1 and for 1 ms after, RDATA has no pulses [KR3.24].

## What a WRITE must put out (all measured by the judge on the recorded edges)
- The new Data Block's first 00 begins 22 bytes (704 us) after the end of the identifier's EDC,
  within 48 us (the judge measures at the first (A1)*: 1088 us, within 48 us).
- WGATE rises at least 32 us after the end of the identifier. Write nothing before the 12 x 00, or
  whole 4E bytes (the first may be cut). Exactly 12 bytes 00; the first of them may lack its first
  boundary transition.
- After the EDC at least one byte 4E; WGATE falls 28 to 256 us after the EDC's end, and
  everything written until then is 4E (the last may be cut).
- Every spacing is 4, 6 or 8 us within 0.5 % [KR3.21]: 20 ns at 4 us, so exact timing (240, 360, 480
  clocks at 60 MHz). No write precompensation.
- The first WDATA pulse is at most 8 us after WGATE rises, WGATE falls at most 8 us after the
  last [KR3.22]. No WDATA pulse while WGATE is 0. WGATE stays 0 on READ and when not found.

## Clocks and run lengths
- 60 and 50 MHz: runs of 25 to 65 ms with 1 to 4 commands, READ and WRITE, both N.
- 20 MHz (40 slots a bit in each thread): one whole turn, 228 ms: a command that is not found
  (READ or WRITE) and then a READ of 512 bytes.
- 16 MHz (32 slots a bit): one WRITE of 8 bytes, N = 1, 10.6 ms, also on the RTL; there the rate is within
  1 % and the displacement within 125 ns. Its 16 command bytes are in the inbox at the start.

## Rules
- `.equ CLK_HZ, 60000000`; all timing derived from `CLK_HZ`. It assembles with
  `keyerasm -D CLK_HZ=` 60000000, 50000000, 20000000 and 16000000.
- `keyerasm --check-timing` (no -D, and at 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT
  line, even a waived one. Waived WAITS lines are allowed.
- One tile. The host starts thread 0; thread 0 may start thread 1. At most 256 words if it fits (then
  it runs on any tile), up to 512 allowed (tile 0 only).
