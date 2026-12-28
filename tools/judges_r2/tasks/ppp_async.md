# Task: `ppp_async`, one end of a PPP link on an asynchronous line

Write `ppp_async.s`: PPP in HDLC-like framing (RFC 1662), full duplex, 8N1 at 115200 baud. Keyer is
one end of the link. It frames the packets its host gives it and sends them on TXD; at the same time,
independently, it receives the peer's frames on RXD, checks them, and gives their contents to the
host with a verdict. The ids KR1.n name the source of each fact. "Octet" is a decoded 8-bit value.

## Pins and line
| Pin | Name | Use |
|---|---|---|
| uo5 (21) | TXD | from Keyer to the peer |
| ui3 (11) | RXD | from the peer to Keyer; mark (1) from the first cycle |
| uo6 (22) | GOOD | 0 after reset; inverted once for each good frame received (not in the RFC) |

- Logic levels: 1 is mark (idle, stop bit), 0 is space (start bit). A transceiver outside the chip
  makes the line's voltages. No control signals are used (KR1.2).
- A character is one start bit (0), eight data bits least significant first, one stop bit (1) (KR1.3).
- The RFC sets no rate (KR1.1); 115200 bit/s is a DTE-DCE rate named by ITU-T V.250 (KR1.20). One bit
  period T is CLK_HZ / 115200 cycles.
- Between characters, inside a frame and between frames, the line stays at mark (KR1.4).
- `uo` pins are 0 from reset. TXD must be 1 within 200 cycles after the start and stay 1 until the
  first start bit. The peer's first start bit comes no earlier than 12 T after the start.

## The frame
`7E | FF 03 | Protocol (2 octets) | Information (0 to 1500 octets) | FCS (2 octets) | 7E` (KR1.5, KR1.6,
KR1.22, KR1.23)
- FCS-16 (KR1.10, KR1.11): start with FFFF. For each octet: XOR it into the low byte, then eight times:
  shift right by one, and if the bit shifted out was 1, XOR with 8408. It covers FF, 03, Protocol and
  Information, before escaping, and no flag. Send the complement, **low byte first**.
  Run over a whole good frame, its two FCS octets included, the register ends at F0B8 (KR1.12).
- Escaping comes after the FCS and covers everything between the flags, the FCS too (KR1.7, KR1.8).
  Octets 00 to 1F, 7D and 7E are sent as `7D` and the octet XOR 20. This is the default map; nothing
  is negotiated here. You need not escape anything else. (The RFC also allows it for 40 to FF except
  5E, never for 20 to 3F or 5E, KR1.9.)
- Every frame starts and ends with a flag. One flag may be the end of a frame and the start of the
  next, and extra flags between frames are allowed (KR1.5), but one opening and one closing flag for
  every frame is the simplest right answer. The first octet ever sent is a flag. Do not hold a
  closing flag back until the next packet comes.
## Host to line: thread 0's inbox
For each packet: length low byte, length high byte, then that many octets (2 to 1502): Protocol and
Information. Firmware adds flags, FF 03, FCS and escapes. Nothing comes between packets.
The host writes a byte every 64 cycles while the inbox has room. It may also stop in the middle of a
packet for several milliseconds: TXD then stays at mark and the frame goes on when bytes come again.
Pace: while the next host byte is waiting in the inbox, at most 2 T of mark between two characters
(also around the flags and the FCS), and the first start bit within 20 T of the start.

## Line to host: an outbox
Everything received goes to the outbox of one thread, either thread, always the same one; the other
outbox stays empty. The host empties it promptly. The stream:
- the octets of each frame's Protocol and Information, un-escaped, in order. Not the flags, FF 03 or
  the FCS. The chip has no memory for a frame, so octets go out before the verdict is known: hold
  back the last two, which turn out to be the FCS when the flag comes. An octet E5 is given as `E5 E5`;
- at the closing flag, the verdict, `E5` and a code:

| Code | Verdict | When |
|---|---|---|
| 01 | good | none of the below |
| 02 | FCS error | at least 4 octets, and the FCS is wrong |
| 03 | invalid frame, not an FCS error (KR1.14) | fewer than 4 octets between the flags, **even if the FCS fits**; or `7D` straight before the closing flag (an abort); or any character of the frame with a 0 where its stop bit belongs |
| 04 | not for us (KR1.6) | the FCS is good but the first two octets are not FF 03 |

If several fit, 03 goes before 02, and 02 before 04. For 02, 03 and 04 the host throws the frame's octets
away (the RFC's "silently discard"): which ones it gets is free, but no more than the frame had, and E5
is still doubled.
- The verdict is in the outbox, and for a good frame GOOD has changed, after the last data bit of the
  closing flag has begun and within 20 T after the end of its stop bit. GOOD does not change for
  codes 02 to 04.
- The closing flag also opens the next frame, which may follow without another flag and without a gap.
  After any discarded frame the next frame must be received whole.
- Two flags with nothing between them are an empty frame: no verdict, nothing in the outbox (KR1.5).
- Order of work on reception (KR1.8, KR1.13): an octet below 20 is dropped before anything else,
  wherever it comes, also between `7D` and the octet that follows it: equipment on the way put it in.
  Then `7D` is removed and the next octet XORed with 20. Then the FCS and the count of octets.

What the peer does: it starts with a flag; sends frames of 6 to 1506 octets (counted un-escaped, with
FF 03 and FCS), and bad ones, some shorter than 4; never one of exactly 4 or 5 octets; escapes what it
must, and sometimes octets from 40 to FF except 5E; characters come back to back or with up to 25 T of
mark between them. Its rate is anywhere from 2.5% below to 1% above
115200, the range V.14 gives for start-stop characters (KR1.21), without other distortion. After a
character with a 0 stop bit the line goes to 1 at the end of that bit and stays there for at least 20 T.

## Timing the judge measures on TXD
Every edge n bits after the start edge of its character (n = 1 to 9) comes between n T / 1.01 - 2 and
n T / 0.975 + 2 cycles after it, and the next start edge no earlier than 10 T / 1.01 - 2 (KR1.21). A
divider of CLK_HZ / 115200 rounded to a cycle meets this easily.

## Worked examples (computed for this sheet: the RFC prints no whole frame)

    LCP Echo-Request  host: 0a 00 c0 21 09 01 00 08 00 00 00 00
                      with FCS: ff 03 c0 21 09 01 00 08 00 00 00 00 6e f1
                      line: 7e ff 7d 23 c0 21 7d 29 7d 21 7d 20 7d 28 7d 20 7d 20 7d 20 7d 20 6e f1 7e
    Protocol only     host: 02 00 00 21     with FCS: ff 03 00 21 e3 e6
                      line: 7e ff 7d 23 7d 20 21 e3 e6 7e
    the second one received: outbox 00 21 e5 01, and GOOD inverts

Printed in the RFC (KR1.7): 7e is sent as 7d 5e, 7d as 7d 5d, 03 as 7d 23, 11 as 7d 31, 13 as 7d 33.

## Rules for the file
- `.equ CLK_HZ, 60000000`, and all timing derived from `CLK_HZ`. It assembles with
  `keyerasm -D CLK_HZ=60000000` and `-D CLK_HZ=50000000`. `--check-timing`, with no -D and at both
  clocks, exits 0 with no LATE, UNBOUNDED or LIMIT line, not even a waived one. Waived WAITS are allowed.
- One tile; both threads allowed. The host starts thread 0 only, at address 0; firmware starts thread 1.
  At most 256 words if it fits (it then runs on any tile); up to 512 are allowed (tile 0 only).

## What is run
At 60 and at 50 MHz, both directions at once: short and long packets, all octet values, 1502 octets,
bad frames between good ones, a host that pauses. A run ends when all is given and received and both
lines have been mark for 100 T, or at twice the time the traffic needs. A last run of about 160,000
cycles has 14 bytes in the inbox before the start and three short frames coming in; there nobody reads
the outbox, and what a right firmware puts in it for them fits its 16 bytes.
