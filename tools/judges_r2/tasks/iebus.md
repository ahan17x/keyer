# Task R2-6: `iebus`, a slave unit on an IEBus (mode 1)

Write `iebus.s`: Keyer is one **slave unit** on NEC's IEBus (the car audio bus; sources: NEC uPD72042B data sheet, NEC
and Renesas V850 manuals; ids KR6.n). It receives frames, checks them, acknowledges them bit by bit inside the
master's timing, sends data and status when asked, and keeps the lock. The judge's Python model plays all other units
(several masters, other slaves).
## Line and pin
- One pin: **uio4** (pin 4), the bus as a wired-AND line (KR6.1): **low = logic 0** (somebody drives), **high = logic
  1** (nobody drives; the pull-up holds it). Use it open drain; never drive it high. A transceiver outside the chip
  makes the differential levels. All other pins are free for your own use.
- A recording starts at reset: the line is high and rests for at least 250 us.
## Bit timing, mode 1 at fX = 6.29 MHz: 39 us a bit (KR6.20)
The master makes **every** falling edge. A bit is low from its fall for the synchronization period; in a 1 the line
then goes high, in a 0 it stays low for the data period too; then it is high until the next fall (KR6.22). The widths
are measured values, no primary source prints them (KR6.23, KR6.24, KR6.26: unverified). All in us, nominal (range the
judge's master uses, edge by edge):

| | |
|---|---|
| fall to fall | 39 (38.4 to 39.6) |
| low of a 1 | 20 (18 to 22) |
| low of a 0 | 33 (31 to 35) |
| start bit: low | 171 (166 to 176); a low of 160 or more is a start bit (KR6.21) |
| start bit's rise to the first bit's fall | 19 (17 to 21) |
| line high between frames | 100 or more |

**A bit your unit sends** (an acknowledge, or data in a read): the master pulls low as for a 1. For a 1 do nothing.
For a 0 pull low too, after the master's fall and before the master lets go (18 us after the fall at the earliest), so
that the line has no gap, and **release 30 to 36 us after the fall** (aim at 33). The master reads the line 26.5 us
after the fall. Drive at no other time.
## Frame (KR6.5): all fields most significant bit first
`start | B | master address 12, P | slave address 12, P, A | control 4, P, A |
length 8, P, A | data 8, P, A | data 8, P, A | ...`
- B = 1: ordinary, one slave. B = 0: broadcast. P: **even** parity of its field (KR6.6). A: 0 = acknowledged, 1 = not
  (KR6.7).
- Length 01H to FFH: 1 to 255 bytes, 00H: 256 (KR6.12). A frame has **at most 32 data fields**, repeats included
  (KR6.3, KR6.13). It ends when all bytes are through or after 32 fields. The rest of a message comes in a later
  frame, whose length field says how many bytes **remain** (KR6.12).
- Control bit 3 = 1: the master sends length and data. Bit 3 = 0: the **slave** sends length and data (with P), and
  the master sends A (KR6.14).
- After A = 1 at the slave address, control or length of an ordinary frame, the frame is over; both sides wait for the
  next start bit.

Example (data sheet p. 42), from the control field on: control F, P 0, A 0; length 10H, P 1, A 0; data 01, P 1, A 0;
data 02, P 1, A 0; ...
## The unit
**Ordinary frames.** Acknowledge each field of a frame for you, or refuse it:
1. Slave address: A = 0 only if it is your address and both addresses have even parity (KR6.10). Otherwise stay silent
   until the next start bit: the frames of other units go on, with their own acknowledges and data.
2. Control: A = 0 only with even parity and (KR6.11):
   | control | meaning | acknowledged |
   |---|---|---|
   | 0 | read status | always |
   | 3, 7 | read data (3: with lock) | not locked, or by the lock's owner; and a message is waiting |
   | 4, 5 | read lock address, low 8 / high 4 bits | only while locked, any master |
   | 6 | read status and unlock | not locked, or by the lock's owner |
   | A, B, E, F | write (A, B: with lock) | not locked, or by the lock's owner |
   | 1, 2, 8, 9, C, D | undefined | never |
3. Write: length A = 0 if its parity is even. Data: even parity: A = 0, take the byte; odd: A = 1, drop it, and the
   master sends it again (KR6.13).
4. Read: send the length and its P; if the master answers A = 1 the frame is over. Then send bytes with P; after A = 1
   send the **same** byte again. Status and lock address have length 1. A data byte is used up only when the master
   has acknowledged it; what is left is sent by the next 3 or 7, from any master allowed to ask, with the remaining
   length.
- Status byte (KR6.16): bits 7:0 = `0 1 0 1 0 L 0 M`; L = locked, M = a message (or the rest of one) waits. Status and
  lock frames give no outbox bytes. Control 5 returns 0000 and the high 4 bits of the lock owner's address.
- **Lock** (KR6.17): after a frame with control 3, A or B whose 32 fields were used before all bytes were through, the
  unit is locked to that master (it may be locked already). When a frame with 3, 6, A or B gets all its bytes through,
  it is unlocked. 0, 4, 5, 7, E, F change nothing. (6 returns the status from before the unlocking.)

**Broadcasts** (B = 0). Yours if the slave address is FFFH, or its high 4 bits equal yours (KR6.9). **Never pull an A
bit low** (KR6.8). Take control A, B, E, F with even parity in all fields; no lock changes. The first data byte with
odd parity ends your reception (KR6.15). While locked, ignore the broadcasts of other masters (KR6.18).

**Frames that break off** (KR6.25): the master may stop between two bits; the line then stays high for 300 us or more,
and a new start bit follows. Drop the frame and take the next one. The judge breaks off only frames with control 7, E,
F, always followed by a whole frame.

Not used by the judge: broadcasts with a read or undefined control, broadcasts of a lock's owner, a 6 frame that the
master never acknowledges, lows of 36 to 160 us, glitches.
## Host interface (thread 0's inbox and outbox)
Inbox: first two bytes, your address: high 4 bits (0H to EH), then low 8. Then, at any time while the line rests,
messages for the masters to read: a length byte (00H = 256) and that many bytes. A message waits as soon as its first
byte is there, at least 200 us before the next start bit. The host feeds the 16-byte inbox as you empty it (a byte
every 64 cycles), so leave the bytes there until you send them. Two messages may be queued.

Outbox (hex; codes after the NEC part's return codes, KR6.19; `0D` is the judge's mark for a data byte). `a b l` =
master address high 8 bits; its low 4 bits, then control; length field:
- write: `04 a b l` after you acknowledged the length; `0D x` for each byte taken; at the end `06` if all bytes came,
  `07` if not (32 fields, broken off);
- broadcast: `08 a b l`, `0D x`, then `0A` or `0B` (also at once after a bad byte; then nothing more from that frame);
- read of data (3, 7): `00` when you acknowledged the control, then `02` if all bytes were acknowledged, `03` if not
  (32 fields, length refused, broken off). A frame refused before its first code gives nothing. The host empties the
  outbox all the time. Order counts; a broken-off frame's end code comes before the next frame's bytes. The last byte
  is out within 100 us after the end of the last bit.
## Rules for the file
- `.equ CLK_HZ, 60000000`; derive all timing from `CLK_HZ`. It must assemble with `keyerasm -D CLK_HZ=60000000`,
  `=50000000`, and `=20000000` (the RTL run and a self-check run at 20 MHz, with the same times on the line).
- `--check-timing` (no -D, 60 and 50 MHz) exits 0, with no LATE, UNBOUNDED or LIMIT line, even a waived one; waived
  WAITS lines are allowed.
- One tile, both threads allowed, the host starts thread 0. At most 256 words if it fits (then any tile), up to 512
  allowed (tile 0).
## What the judge does
It records uio4, decodes it from the edges alone and compares every bit of every frame, your drive times and the
outbox with what these rules give. Runs of 4 to 28 frames, 11 to 86 ms of line time: random masters, addresses, bytes;
lengths 1 to 40 and 256 (one frame of it); every control value; refusals; each kind of spoiled bit; the timing table
at its lower ends, upper ends and random inside. The RTL run (6 ms) has a 2-byte write and a 2-byte read.
