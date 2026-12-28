# Task: `jvs.s`, a JVS I/O board (JAMMA Video Standard, third edition)

JVS joins an arcade game's main board (the master) to its I/O boards (the slaves) over one RS-485 pair and a
"sense" wire from board to board. Keyer is **one slave**: it takes its address, finds the packets meant for
it, checks them, hands them to its host and sends the host's reply as a JVS packet. Ids KR14.n name facts of
the standard; "judge" marks a limit the standard does not give. Bytes are in hexadecimal.

## Pins

| Pin | Name | Meaning |
|---|---|---|
| 21 (uo5) | TX | the RS-485 driver's data input |
| 22 (uo6) | DE | the driver's enable: 1 while Keyer drives the pair |
| 23 (uo7) | SNS_OUT | 0: the sense wire towards the master is at 2.5 V (no address yet); 1: it is pulled to 0 V (addressed) |
| 11 (ui3) | RX | the receiver's output. It stays 1 while Keyer drives: Keyer does not hear itself |
| 12 (ui4) | SNS_IN | from the next board further out: 1 = 2.5 V, that board has no address yet; 0 = 0 V (it has one) or 5 V (there is no such board) |

A transceiver and sense circuit outside the chip make the levels (KR14.3, KR14.26). TX does not matter while DE
is 0, but must already be 1 when DE rises and stay 1 whenever no character is being sent with DE at 1.

## Wire

115200 bit/s, idle 1, one start bit (0), 8 data bits D0 first, one stop bit (1), no parity (KR14.1, KR14.2).
The standard gives no rate tolerance (KR14.33, unverified). Judge: the others send up to 1% fast or slow, with
0 to 200 us of idle line between two characters of a packet; every edge Keyer makes inside a character is
within 0.3 us of its place counted from the start edge, and the next start edge comes no earlier than 10 bits
after the last, less 0.3 us.

## Packets

`E0, node, count, data..., SUM`. In an answer, node is 00 (the master) and the first data byte is the status (KR14.5).
- `count` is the number of bytes after it, SUM included: 02 to FF here; both ways must work up to FF (KR14.6).
- `SUM` is the low 8 bits of the sum of node, count and data (KR14.7).
- Marker code: after the leading E0, each byte E0 or D0 (in node, count, data or SUM) is sent as two characters,
  D0 and the byte less one: E0 as `D0 DF`, D0 as `D0 CF`. A receiver drops the D0 and adds one to the next
  character. Count and SUM are of the bytes before this code (KR14.8, KR14.9). The standard's example: the
  bytes `10 08 C9 00 E0 12 F3 A9 D0 FF 91` go out as `E0 10 08 C9 00 D0 DF 12 F3 A9 D0 CF FF 91` (KR14.10).
- E0 always starts a new packet, also in the middle of an unfinished one or right after a D0; the unfinished one
  is dropped without an answer (KR14.11). Characters outside a packet are ignored.

Whole packets: reset `E0 FF 03 F0 D9 CB`; set address 1 `E0 FF 03 F1 01 F4` and its answer `E0 00 03 01 01 05`;
the SUM-error answer `E0 00 02 03 05`; to node 1, data `32 01 E0`: `E0 01 04 32 01 D0 DF 18`; an answer with
data `01 01 D0`: `E0 00 04 01 01 D0 CF D6`.

## What Keyer does by itself

- **No address** at the start and after a reset: SNS_OUT is 0 (KR14.29), and only packets to FF count.
  Answers of other boards (node 00) are on RX too and are never for Keyer.
- **Reset**, data `F0 D9` to node FF, right SUM: forget the address, SNS_OUT 0 within 500 us of the packet's end
  (judge), no answer. It may come once or twice in a row (KR14.23).
- **Set address**, data `F1 n` to node FF, n = 01 to 1F (KR14.4, KR14.24). Keyer takes it only if it has no address
  and SNS_IN was 0 while the packet came in; SNS_IN is steady from its first to its last bit and may change 2 us
  after (KR14.27, KR14.28). Then n is its address, it answers with data `01 01`, and SNS_OUT goes to 1 while DE is 1
  for this answer (the moments of DE's edges included) and at most 1 ms after the request's end (KR14.15, KR14.28).
  In any other case: nothing, no answer. Right turn but wrong SUM: answer with data `03`, no address taken.
- **Other packets to FF** (such as `F2 01`), and packets to FF with a wrong SUM except the case above: nothing.
- **A packet to its own address, wrong SUM**: tell the host (below) and answer at once with data `03` (KR14.14,
  KR14.32), without taking anything from the inbox.
- **A packet to its own address, right SUM**: tell the host, take the reply from the inbox and send it.
- **Any other address**: nothing on any pin, nothing to the host (KR14.12).

## Host interface (thread 0's outbox and inbox)

- **Outbox**, for each packet to Keyer's own address: `E0`, then count and each data byte in the marker code
  (E0 as `D0 DF`, D0 as `D0 CF`), then a verdict byte: `00` right SUM, `01` wrong SUM. Node and SUM are not
  passed on. The verdict comes at most 100 us after the packet's end (judge). Example, `E0 01 04 32 01 D0 DF 18`
  on RX: `E0 04 32 01 D0 DF 00`. Of a packet cut short the host may see any beginning of this, or nothing, never
  a verdict. Nothing else goes to the outbox. In the RTL run the host may need 80 us to fetch a byte.
- **Inbox**, for each packet with verdict 00: the answer's count (02 to FF), then count - 1 bytes, status first,
  plain (no marker code). Keyer adds E0, node 00, the marker code and SUM. The first byte comes at most 400 us
  after the verdict left the outbox, the others follow at one a 64 cycles as the inbox has room. The reply
  may be there before the request (RTL run). The host decides the status and what a command means, and keeps the
  last answer for command 2F, "send again" (KR14.31): to Keyer that is a request like any other.

## Answer timing (from the end of the request's last stop bit)

- DE rises 0 to 100 us after it (KR14.17), also when the host's reply is not there yet.
- The first start bit comes 100 us to 1 ms after it (KR14.18, KR14.19).
- At most 500 us of idle line between two characters, and the whole answer lasts at most 200 us times its bytes
  (E0, node, count, data and SUM, counted before the marker code) (KR14.20, KR14.21).
- DE falls 0 to 100 us after the end of the answer's last stop bit (KR14.17), not more than 0.3 us early.
- At all other times DE is 0, from reset on. The judge allows 1 us of error in the request's end. A reset may
  act on SNS_OUT from the middle of the last stop bit.

## Runs

- RX and SNS_IN are set at the first cycle (before it all `ui` read 0). RX is 1 for at least 200 us after the thread
  starts; then the first packet may come (the standard gives a slave 1 s, KR14.22; shortened here). The next
  packet starts at least 100 us after DE falls, or after the last packet if Keyer did not answer it; the next
  after a set address, at least 100 us after its answer.
- A run holds 2 to 40 packets and lasts 19 to 70 ms: start-up and polling of a board, random data and lengths, a chain
  of three boards, counts D0, E0 and FF, wrong SUMs, cut packets. They run at 60 and 50 MHz. One short run for the RTL
  (an address, one request with the reply already in the inbox) is at **CLK_HZ = 25000000** for 6.4 ms.

## Rules

- The file is `jvs.s`. `.equ CLK_HZ, 60000000`, all timing derived from `CLK_HZ`. It assembles with
  `keyerasm -D CLK_HZ=60000000`, `=50000000` and `=25000000`.
- `keyerasm --check-timing` (as it is, and with -D at 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line,
  even a waived one (waived WAITS lines are allowed).
- One tile, both threads allowed, thread 0 started by the host. At most 256 words if it fits (it then runs on any
  tile), up to 512 allowed (tile 0 only).
- The judge records the pins and the outbox, reads the packets with its own decoder, and compares the answers with
  what the host gave and the outbox with what was sent, and every limit above with the edges.
