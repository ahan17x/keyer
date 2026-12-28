# Task: `x10_plc`, an X-10 power line controller on a TW523 interface

Write `x10_plc.s`: the "O.E.M. product" side of the X-10 two-way interface TW523 (a
PL513 with a receive output). The host gives it X-10 codes to send. It sends them timed
from the mains zero crossing, listens to what comes back meanwhile, tells the host
whether the line carried its code, and hands every code it hears from others to the
host. The interface box, outside the chip, makes the 120 kHz bursts, the levels and the
isolation; the pins carry its logic signals. Ids such as KR15.3 name facts;
"unverified" ones are choices of this sheet, because the source does not say.

## Pins

| Pin | Signal | Level |
|---|---|---|
| ui3 (11) | ZC, zero crossing detect, input | square wave, 60 Hz |
| ui4 (12) | RX, "X-10 received" output of the TW523, input | 1 at rest, **low = binary 1** (KR15.23) |
| uo5 (21) | TX, transmit envelope to the TW523, output | **high = burst**, 0 at rest (KR15.6) |

## Line code

- **Half cycle.** Every ZC edge, rising or falling, is a zero crossing and begins
  a half cycle of about 8.333 ms (KR15.1). One bit is sent per half cycle. Each
  edge is 0 to 100 us late, each by its own amount (KR15.2), so time every half
  cycle from its own ZC edge. A block may begin on either edge (KR15.36, unverified).
- **A 1 on TX** is three envelopes, one for each mains phase, starting 0, 2.778
  and 5.556 ms after the ZC edge (KR15.7, KR15.8). **A 0** is TX low for the whole
  half cycle.
- **Limits:** each envelope starts within 50 us, either side, of its place
  (KR15.3; for the second and third this is unverified, KR15.9) and is 1 ms wide,
  -50 +100 us (KR15.4). One clock cycle of rounding is allowed on top.
- **Block:** 22 half cycles (KR15.10): the start code 1 1 1 0, then the house code
  H1 H2 H4 H8, then the key code D1 D2 D4 D8 D16, each of these nine bits sent true
  in one half cycle and complemented in the next (KR15.11 to KR15.13).
- **Example** (KR15.14), house code A = 0110, key number 2 = 11100:
  `1110 01 10 10 01 10 10 10 01 01`
- **Transmission:** n equal blocks with no gap. n is 2 for every code but Dim
  (01001) and Bright (01011), which run for n >= 2 (KR15.18, KR15.20).

## What comes back on RX

- **Bit.** For a 1, RX is low from at most 200 us to at least 1 ms after the zero
  crossing, once per half cycle; for a 0 it stays high (KR15.24, KR15.26).
  **Sample it once, 500 to 700 us after the ZC edge** (KR15.25). In one run RX
  moves at random outside 450 to 750 us after each edge: do not look there.
- **Block.** RX carries whole blocks of the same 22 half cycles, always with a
  right start code. In a good block three 1s in a row are the start code. The TW523 puts a
  block out in step with the *second* block of a pair; of a longer Dim or Bright
  run it puts one out with the 2nd, the 5th, the 8th ... block (KR15.22, KR15.27;
  the positions are unverified, KR15.28).
- **Your own transmissions come back too** (KR15.29), in step with your own blocks.
- **Bad block:** a house or key bit whose two half cycles are equal. The whole
  block is thrown away: do not look for a start code until its 22 half cycles are over.
- **A lone 1** outside a block is not a code: no record.

## Host interface: thread 0's inbox and outbox

**Command**, 3 bytes: house code (0 to 15), key code (0 to 31), n (2 to 8). The
codes are the printed bits, first bit most significant: A = 0110 = 0x06, key number 2 =
11100 = 0x1C, Dim = 0x09. The host never sends Extended Code (0x0F) or Extended Data
(0x19): the TW523 cannot receive them (KR15.33) and the source does not give the order or
repetition of their data bytes. Commands may queue up; send them in order.

**Records** in the outbox:

| Bytes | Meaning |
|---|---|
| `0x20` | a transmission of yours is over; RX gave at least one block during it and every one was exactly what you sent |
| `0x21` | a transmission of yours is over; RX gave no block during it, or any block that was different or bad |
| `0x10 + house`, `key` | a good block on RX that began while you were not sending |
| `0x30` | a bad block on RX that began while you were not sending |

During your own transmission nothing but its one 0x20 or 0x21 is pushed. After
0x21 do not send again by yourself: the host decides. Each record is complete at
most 4 half cycles after the last half cycle of its block or transmission.

## When to start

- **Free line** (KR15.19, KR15.30; the length is unverified, KR15.31): start only
  after at least 6 whole half cycles, one after the other, in which you did not send and
  RX had neither a 1 nor any part of a block (good or bad). This also makes the silence of
  3 line cycles between two transmissions. After reset, watch 6 half cycles first: the first
  burst comes at the 7th ZC edge or later. Count them whether or not a command waits.
- **Latest start:** 4 half cycles after the first ZC edge at which the line is free
  and the 3 bytes are in the inbox.

## Rules for the file

- `.equ CLK_HZ, 60000000`; derive all timing from `CLK_HZ`. It must assemble with
  `keyerasm -D CLK_HZ=60000000`, `=50000000` and `=300000`. `--check-timing` (no -D, 60
  and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line, even a waived one (waived
  WAITS lines are allowed).
- One tile, both threads allowed; the host starts thread 0 only. At most 256 words
  if it fits (then it runs on any tile), up to 512 allowed (tile 0 only).

## What the judge does

- It plays the TW523, the mains, another transmitter, and a two-way module that answers
  a Status Request with Status = on or off (KR15.32). It decodes TX from the recorded
  edges and checks codes, envelopes, starts, silences and records.
- **Clocks.** The line is slow, so one pair is run at 60 MHz and one at 50 MHz
  (about 0.45 s of line time each). All longer runs (up to about 9 s of line time)
  and the RTL run (0.5 s) are at **CLK_HZ = 300000** with the line times unchanged.
  There 50 us is 15 cycles, about seven instructions of one thread, so have the bit
  ready before the ZC edge.
- **Start of a run.** The recording starts at reset. TX is 0; ZC is 0 and RX is 1; the
  first ZC edge rises about 2 ms after reset. TX stays low until the first transmission.
  Commands come at the start or later, also in the middle of a block on RX.
- **Errors.** What comes back during a transmission is missing, another valid code,
  or bad; blocks from others have one half cycle wrong; a lone 1 falls into the
  wait before a start. Everything after an error must work as before.
