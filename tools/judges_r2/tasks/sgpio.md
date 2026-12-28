# Task R2-27: `sgpio.s`, the target of an SGPIO bus (SFF-8485 Revision 0.7)

Write Keyer firmware that is the **target**: the backplane side of the serial GPIO bus between a disk controller
(the initiator, played by the judge) and a backplane. The initiator clocks bit streams out; the target shows them on
indicator pins, reports them to its host and answers on SDataIn at the same time. Ids in brackets name rows of the
judge's fact list; [sheet] marks a choice of this sheet where the source leaves it open.

## Pins

| Signal | Keyer pin | Direction |
|---|---|---|
| SClock | ui3 (11) | in |
| SLoad | ui4 (12) | in |
| SDataOut | ui5 (13) | in (data from the initiator) |
| SDataIn | uio4 (4) | out, open drain: 0 is driven low, 1 is released, never driven high [KR27.3, 4] |
| OD0.0 OD0.1 OD0.2 OD1.0 OD1.1 OD1.2 | uo2 to uo7 (18 to 23) | out, indicators of drives 0 and 1 |
| OD2.0 OD2.1 OD2.2 OD3.0 | uio0 to uio3 (0 to 3) | out, indicators |
| OD3.1 OD3.2 | uio5, uio6 (5, 6) | out, indicators |

An indicator pin is 1 for on, 0 for off [KR27.21]. Twelve indicators are the four drives of a SAS 4i cable
[KR27.25]. Pin uio7 is free: the judge ignores it (the threads may signal each other on it). Pull-ups and 3.3 V
levels are the board's.

## The bus

- Bits are latched at the **falling** edge of SClock [KR27.12]. SLoad and SDataOut are steady from 200 ns before to
  4400 ns after that edge [KR27.8, 9]; they usually change at the rising edge but may do so anywhere outside that
  window, so do not sample at the rising edge.
- The clock period is 10 us (100 kHz) to 31.25 ms [KR27.5], high for at least 4.4 us and low for at least 4.7 us
  [KR27.6, 7]. It is not constant [KR27.26]: it varies from clock to clock, and SClock can pause at either level.
- **Start rule** [KR27.14, 16]: a latched SLoad of 1 that directly follows five or more latched 0s ends a bit
  stream, and the next clock is bit 0 of a new one. This holds at every place, whether or not a stream is running. A
  1 after fewer than five 0s is never a start. The 0s are counted over all latched clocks (L0 to L3 too).
- Bits 0 to 3 carry L0 to L3 on SLoad (any pattern); then SLoad is 0 up to the stream's last bit, where it is 1
  [KR27.15]. SDataOut carries OD0.0, OD0.1, OD0.2, OD1.0, ...: bit i is OD(i/3).(i mod 3) [KR27.21, 28].
- A stream has 12 bits or more, in any number, not only multiples of 3 [KR27.19]. The judge sends up to 240 (the
  source's largest table has 192). Because an initiator can be reset and start again at any time [KR27.27], it also
  sends streams of 6 to 11 bits, and a stray SLoad of 1 past L3 that is no start.
- Clocks before the first start are not a stream: nothing is reported, no indicator changes, SDataIn stays released,
  no inbox byte is used up by them. The first clock can latch SLoad = 1; no five 0s came before it, so it is no
  start.

## SDataIn: what the host gives (thread 0's inbox)

One **record** per stream, in order: a byte for each drive the target supports in this stream, drive 0 first, then
the byte 0x80. In a drive's byte, bit 0 is IDn.0, bit 1 IDn.1, bit 2 IDn.2 and bits 7:3 are 0 [KR27.23, 29]. The
stream's bits past the record's drives are 1 (released) [KR27.24]. Example: `05 02 80` gives 1 0 1 0 1 0 1 1 1 1 ...

- Zero drives is allowed (`80` alone). A record never holds more drives than its stream has begun (a stream of 13
  bits: up to 5), so at a stream's end at most its 0x80 is still in the inbox. The one exception is a stream cut off
  by a reset (below).
- The host writes from the start of the run, one byte every 64 cycles while there is room, all records in one go: a
  stream's record is there in time. After the last one that a stream uses, there is one more record, `80`.
- At the pin, SDataIn must be steady from **610 ns before** each falling edge of SClock to **4400 ns after** it.
  (610 = 200 setup + 300 rise + 2 x 50 cable + 10 skew [KR27.8, 10, 11]; 4400 is the hold time [KR27.9].) Changing
  it soon after SClock's rising edge, as the source advises [KR27.13], meets both.

## Indicators

- Driven to 0 (off) from 100 us after the start of the run at the latest [sheet]. The uio pins are inputs with
  pull-ups at reset, so they must be made outputs.
- For bits 0 to 11 of a stream, the pin takes the bit's value at any time after the falling edge that latches the
  bit, and **at the latest 10 us after the falling edge that latches the stream's last bit** [sheet]. It changes at
  most once for that, and otherwise keeps its level: no blink, no detour.
- After a stream of under 12 bits, the indicators it had no bit for are not judged until 10 us after the end of the
  next stream that has one.

## Report to the host (thread 0's outbox)

- For each drive of a stream, in order, one byte: bit 0 = ODn.0, bit 1 = ODn.1, bit 2 = ODn.2, bits 7:3 = 0. If the
  stream ends inside a drive, the bits not sent are 0.
- Then the end byte `0x80 | (r << 4) | L`: L has L0 in bit 0 to L3 in bit 3, and r = the stream's number of bits mod
  3 (0, 1, 2).
- Each byte at most 50 us after the falling edge that latches its last bit (for the end byte, the stream's last bit)
  [sheet]. Nothing else goes into this outbox.
- Example: 13 bits, SLoad L0..L3 = 0 0 1 0, SDataOut = 1 1 0  0 0 1  0 1 0  1 1 1  1 is reported as
  `03 04 02 07 01 94`.

## The initiator goes away

When SClock, SLoad and SDataOut have all been 1 for 64 ms without a break, all indicators go off [KR27.20]: **not
before 64 ms and at the latest 68 ms** [sheet] after the last of the three went to 1. In the same window [sheet]
push one byte `0xC0`, and release SDataIn if it was low. One 0xC0, however long the lines stay at 1. A line that
goes low for 20 us or longer starts the 64 ms again [sheet]: SLoad or SDataOut while SClock rests at 1, or SClock
itself with one clock.

If this cuts off a stream: its whole drives have been reported (each with its third bit), a drive not complete is
not reported, there is no end byte, and the rest of its record up to 0x80 is thrown away (up to 11 bytes, at least 1
ms before the next clock). Its bits may or may not have reached the indicators. Afterwards the target is as at power
on [sheet]: the count of 0s is 0 and it waits for a start by the start rule. The next record is for the next stream.

## A run

The recording starts at reset: `uo` is 0, `uio` are inputs with pull-ups. The three bus lines are 1 (from the second cycle) for 300 us, then
the first falling edge of SClock comes, sometimes in the middle of a stream. After the last stream SClock and SLoad
rest at 0. Runs last 2 to 8 ms at 60 and 50 MHz, and 60 to 145 ms for the long pauses, one at 60 MHz and the others
at **20 MHz** (`-D CLK_HZ=20000000`; all times above unchanged). The host empties the outbox at once; in the RTL run
(60 MHz, about 1.2 ms) it is slower, with at most 16 report bytes in all.

## Rules

- The file is `sgpio.s`, with `.equ CLK_HZ, 60000000` and all timing derived from `CLK_HZ`. It must assemble with
  `keyerasm -D CLK_HZ=` 60000000, 50000000 and 20000000. `--check-timing` (60 and 50 MHz) exits 0 with no LATE,
  UNBOUNDED or LIMIT line, not even a waived one (waived WAITS lines are allowed).
- One tile, both threads allowed, thread 0 started by the host at address 0. At most 256 words if it fits (then it
  runs on any tile), up to 512 words allowed (tile 0 only).
