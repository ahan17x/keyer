# R2-21 e1_hdb3: one end of an E1 line (2048 kbit/s, HDB3, G.704 frames)

**Role.** The firmware is the terminal at one end of an E1 line, full duplex.
It sends a framed 2048 kbit/s signal in HDB3 without a break, with the host's
bytes in time slots 1 and 2 (2 x 64 kbit/s). At the same time it receives such
a signal from the far end, which has a clock of its own, finds the frames, gives time
slots 1 and 2 to the host, and answers a loss of frame alignment with the remote alarm.
Numbers in brackets are fact ids (ITU-T G.703, G.704, G.706, G.732, G.823, O.162).

## Pins
| Pin | Signal |
|---|---|
| uio4 (4) `TP` | out: 1 during a positive pulse |
| uio5 (5) `TN` | out: 1 during a negative pulse |
| ui3 (11) `RP` | in: 1 during a positive pulse |
| ui4 (12) `RN` | in: 1 during a negative pulse |

The line has three levels; a transceiver outside the chip makes them from TP
and TN (both 0: no pulse) and turns the received ones into RP and RN. It recovers no
clock. All other output pins are yours (scratch, flags); nobody looks at them.

## Host
- Bytes to send: thread 0's **inbox**. The first message (at most 16 bytes of
  it) is there before the start and the host keeps the inbox filled until that
  message is over. A later message of at most 16 bytes arrives all at once.
- Bytes received: thread 1's **outbox** (`PUSH` in thread 1), slot 1 then slot 2
  of each frame. The host empties it; on the RTL it needs up to 2000 cycles a byte.
  Thread 0's outbox is not looked at. Thread 0 starts thread 1 (`START`).
- Bit 7 of a byte is bit 1 of its time slot, sent and received first.

## The line signal, both directions
- 2048 kbit/s; a unit interval (UI) is 488.28 ns. A mark is a pulse in the first half
  of its UI (244 ns), a space is no pulse [KR21.1, .3].
- HDB3 [KR21.8-.10]: a 1 is a mark whose sign is opposite to the mark before
  (B). Each block of four 0s in a row becomes `000V` or `B00V`; V is a mark of the
  **same** sign as the mark before it. Choose so that the number of B marks since the
  last V is odd (ones count, and the B of B00V): odd so far, `000V`; even
  (0 too), `B00V`. So V marks alternate in sign. Blocks run across slot and
  frame borders. Before the first V either choice is right.
- Receiving [KR21.11]: a mark of the same sign as the mark before it, after two
  spaces, is a V: it and the three bits before it are 0s. Other marks are 1s.
- Frames [KR21.12-.16]: 256 bits, slots 0 to 31 of 8 bits, no gap between frames. Slot 0,
  bits 1 to 8, in turn: `1 0 0 1 1 0 1 1` (0x9B; bits 2 to 8 are the frame
  alignment signal, FAS) and `1 1 A 1 1 1 1 1` (0xDF for A = 0, 0xFF for A = 1).
  CRC-4 is an option of G.704 in bit 1 and is not used here: send bit 1 = 1.

Example (worked from the rule; the source prints none). The mark before was -,
and the number of B marks since the last V is even. FAS frame, slots 1 and 2 = 0x00, slot 3 = 0xFF:
`+00-+0-+ 000+-00- +00+-00- +-+-+-+-`.

## Sending
- TP and TN both driven low within 20 us of the start (before that the pads read 1
  through pull-ups), first pulse within 250 us of the start. It is bit 1 of a frame, of either
  kind. From then on the signal never stops, whatever the receiver does.
- Slots 1 and 2 carry the next inbox byte if there is one, else 0xFF; no 0xFF inside a
  message. An arriving message starts at most 3 frames later (the first: 3 frames after the first pulse). Slots 3 to 31 are 0xFF [KR21.19].
- Pulse width 219 to 269 ns [KR21.4]: 14 to 16 cycles at 60 MHz, 11 to 13 at 50 MHz. Mean width of the
  positive pulses / mean width of the negative ones: 0.95 to 1.05 [KR21.5].
  TP and TN never both 1.
- Mean bit rate within 50 ppm of 2048 kbit/s [KR21.2], with CLK_HZ taken as exact. A frame is
  7500 cycles at 60 MHz (29.297 a bit) and 6250 at 50 MHz (24.414 a bit), so
  one whole period per bit is not enough. (Timing from the received signal is allowed too.)
- Jitter of the rising edges against an even grid [KR21.6, .7]: at most 1.5 UI peak to
  peak below 100 kHz, and at most 0.2 UI from 18 to 100 kHz (first-order high pass,
  third-order Butterworth low pass). Edges that all lie within 29 ns of an even grid
  always pass. Corrections of a cycle or two spread over the frame measure 0.02 to 0.06 UI;
  one correction of 10 or 12 cycles once a frame measures 0.31 UI and fails.
  Each edge must also be within 0.25 UI of a whole number of UIs after the last.

## Receiving
- The far end's rate is off by up to 50 ppm; pulses are 219 to 269 ns wide; in some runs
  the edges carry sine jitter of 1.5 UI peak to peak at 2.4 kHz, or 0.2 UI at 18 or at 100 kHz [KR21.27]
  (244 ns pulses, no rate error). No bit error is allowed in any of them.
- The signal starts in the middle of a frame, 0 to 6 frames after the start; before that RP = RN = 0.
- Its bit 1, A, spare bits and slots 3 to 31 can be anything; do not act on them.
- **Alignment is recovered** [KR21.21-.23] when bits 2 to 8 are the FAS in some frame n, bit 2 is
  1 in the same place of frame n + 1, and the FAS is there again in frame n + 2. If either check
  fails, the search goes on in frame n + 2, just after that place.
- **Alignment is lost** [KR21.20] at the third wrong FAS in a row. One or two wrong ones change
  nothing: pairs keep coming, A stays 0. After a loss, search again.
- In alignment, push slots 1 and 2 of every frame. The first pair is from the frame of the second
  FAS or a later one within the limit below; from then on no frame is left out.
  A pair is in the outbox at most 2 frames after its frame ended. The frame with the third
  wrong FAS may still give its pair; after it nothing until alignment is recovered.
- **Bit A sent** [KR21.17, .24, .26] is 1 from the start until alignment, 0 in alignment, 1
  again after a loss; it changes once each time, never back and forth, and never
  before its cause.

Limits (1 frame = 125 us). The sources say "as soon as possible"; the numbers are this sheet's:
- signal starts, or its FAS is right again -> A = 0 and pairs coming: 12 frames. 20 frames where
  the far end's slot 1 is 0x1B in every frame (it looks like the FAS; there bit 2 is 0).
- third wrong FAS -> A = 1: 8 frames.
- the line goes dead (RP = RN = 0, for 20 frames, from the middle of a frame) -> A = 1: 14 frames. A = 1 may
  come at once. After the cut at most 8 pairs, the first of any value, the rest 00 00. Then the
  signal comes back at another place in the frame.

## What the judge does
At 60 and at 50 MHz, runs of 36 to 68 frames (225,000 to 510,000 cycles), recorded from the start: short messages with pauses (1, 5, 16, 2 bytes); 60 bytes with every far-end slot in use; mostly
zeros and lone ones both ways; the simulated FAS; the three jitters; two, one and ten wrong FAS in a
row; the dead line. In each it decodes TP and TN from the edges alone, checks every
bit of every frame, the host's bytes, bit A and the outbox bytes. Widths, rate and
jitter are measured on the first run, and on the RTL run: 22 frames at 60 MHz, 16 bytes in the inbox.

## Rules for the file
- `e1_hdb3.s`; `.equ CLK_HZ, 60000000` and all timing derived from `CLK_HZ`; it must assemble
  with `keyerasm -D CLK_HZ=60000000` and `=50000000`. `--check-timing` (no -D, 60 and 50 MHz)
  exits 0 with no LATE, UNBOUNDED or LIMIT line, even a waived one (waived WAITS lines are allowed).
- One tile, both threads, thread 0 started by the host. At most 256 words if it fits (then it
  runs on any tile); up to 512 are allowed (tile 0 only).
