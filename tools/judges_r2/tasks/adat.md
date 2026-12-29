# Task R2-40 `adat`: an ADAT optical receiver

Write `adat.s`: Keyer receives an ADAT stream (eight 24-bit audio channels on one
line) and hands the host one channel and the user bits of as many consecutive
frames as it asks for. Ids (KR40.n) are fact numbers.

## The line

- **Pins.** The stream comes in on **ui3 (pin 11)**, and the same signal on
  **uio4 (pin 4)**: use either or both. Never drive uio4. No other pin is
  judged; uo2 to uo7, uio0 to uio3 and uio5 to uio7 are free for your own use.
- The wire is light in a fibre; an optical receiver outside the chip makes
  the logic signal (high = light, KR40.8).
- **Rate.** 32,000 frames a second of 256 channel bits: **8.192 Mbit/s**, the
  source's lowest standard rate (KR40.10, KR40.11). A bit is 122.07 ns: 7.324
  cycles at 60 MHz, 6.104 at 50 MHz; a frame is 31.25 us: 1875 and 1562.5
  cycles. The sender's rate is off by up to 100 ppm either way (this limit
  is unverified: the judge's choice, KR40.21). Its edges have no jitter but
  the rounding to a chip clock cycle, and any phase to your slots.
- **Coding (NRZI).** A channel bit 1 is a change of level at the start of the
  bit, a 0 is no change (KR40.1). The level itself means nothing: a frame may
  start with a rising or a falling edge, and it changes from frame to frame.
- **Frame (KR40.2 to KR40.6),** channel bits in the order sent:

| Bits | Content |
|---|---|
| 0, 5, 10, ... 245 | always 1 (clocking bits) |
| 1 to 4 | the four user bits, the highest first |
| 5 + 30 c to 34 + 30 c | channel c (0 to 7): six times a 1 and four sample bits, the sample's highest bit first |
| 245 | 1 |
| 246 to 255 | ten 0s: the sync |

  Bit order: KR40.17 (a published receiver's; the patent leaves it open).
- Frames follow each other without a gap (KR40.7). Edges are at most 5 bit times
  apart (KR40.19), but 11 across the sync (bit 245 to bit 0 of the next frame).

**Example.** User bits 0xA, channel 0 = 0x123456. Channel bits 0 to 35 (the
last one begins channel 1):

    1 1010  1 0001  1 0010  1 0011  1 0100  1 0101  1 0110  1

and the line's level during them, if it was 0 before:

    1 0011  0 0001  0 0011  0 0010  1 1000  1 1001  0 0100  1

A frame of nothing but ones has 246 ones, one of zeros has 50 (KR40.15).

## Which frames count

- A **sync end** is the first edge after 8 or more bit times without one
  (KR40.14): bit 0 of a frame.
- A frame is **good** if its sync end came 256 clocks (give or take 1) after the
  sync end before it (KR40.13). Only then is the data reliable (KR40.16). The
  test streams have only right distances (256) and distances at least 5
  clocks off, so any limit from 2 to 4 clocks does.
- **Never deliver a frame that is not good**: not the first one after the line
  starts, and not one after a break.
- A **break** is a frame that has 1 to 10 groups of five bits too few or 1 to 19
  too many, or a line that stands still from the middle of a frame for up
  to 10 frame times and then goes on in the middle of a frame. It never falls
  before bit 195, and only channels 0 to 5 are asked for then. The frame it
  falls in began well: its bytes may be given or left out, but if given
  they are right. At least 8 whole frames lie between breaks.

## The host

- Thread 0 is started by the host; start thread 1 yourself if you want it.
- **Request**, into thread 0's inbox: two bytes, the channel (0 to 7) and the
  number of frames n (1 to 255). More requests may follow at any time, also
  while one is being served (the host sends a byte every 64 cycles while the
  inbox has room). Serve them in order.
- **Answer**, in thread 0's outbox: for each of n frames four bytes: the user bits
  (0 to 15; first user bit = bit 3), then the sample's bits 23 to 16, 15 to 8
  and 7 to 0. Nothing else; thread 1's outbox stays empty.
- **Which frames.** The first is the good frame in progress when the request
  has come, or one of the next four good ones (for a queued request: of the
  four after the last frame delivered). Then every frame, none
  skipped or repeated. After a break, go on with one of the first four good frames.
- **When.** All four bytes of a frame are in the outbox at most two frame times
  (62.5 us) after that frame's end (its bit 255), except a frame that a break
  falls in. The host takes bytes out at once, except in the RTL run.

## Runs

- A recording starts at reset, when `uo` pins are 0 and `uio` pins are inputs. The
  line stands still, high (from cycle 1 on) or low, for 5 to 20 us, in one test 300 us;
  then the stream starts in the middle of a frame and goes on to the end of the
  run. The first request may be there before the stream.
- Runs last from about 15 to 270 frames (0.5 to 8.5 ms), at 60 and at 50 MHz.
- The RTL run, at 60 MHz: channel 3 for 2 frames and channel 7 for 2 frames,
  both requests in the inbox at the start, 66,885 cycles; there the host may
  need 2000 cycles a byte (the 16 bytes fit the outbox).

## Rules

- The file is `adat.s`, with `.equ CLK_HZ, 60000000` and all timing derived from
  `CLK_HZ`; it must assemble with `keyerasm -D CLK_HZ=60000000` and `=50000000`.
- `--check-timing` (without -D, and at 60 and 50 MHz) exits 0 with no LATE,
  UNBOUNDED or LIMIT line, even a waived one; waived WAITS lines are allowed.
- One tile, both threads allowed. At most 256 words if it fits (then it runs on
  any tile); up to 512 words are allowed (tile 0 only).

## What the judge does

It plays the sender on the two pins, records them, reads every frame back from
the recorded edges alone, and compares the outbox with the channels asked for,
by the rules above: random samples, silence, full scale, single ones, both starting
levels, every channel, 1 to 255 frames, requests before and during the stream,
the rate 100 ppm off both ways, breaks. It checks that uio4 is not driven, the size
and the timing report, and that edited copies of the recording no longer fit.
