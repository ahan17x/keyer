# Task: `crsf.s`, a flight controller on the CRSF serial link

CRSF (TBS Crossfire) links an R/C receiver and a flight controller. Keyer is the **flight controller**, address
**0xC8**, on the dual-wire full-duplex UART. The judge plays the R/C receiver. `KR28.n` are the judge's fact
numbers; "sheet" marks a number the source leaves open and this sheet sets.

## Pins and line
- **RX = ui3 (pin 11)**, from the tester; **TX = uo5 (pin 21)**, to the tester. Every other pin that firmware may
  write (uio0-7, uo2-4, uo6, uo7) is unconnected and not judged: use them between the threads if you like. A
  transceiver-free 3.3 V logic line, not inverted (KR28.2).
- 416666 baud, 8N1 (KR28.1): idle high, start bit 0, 8 data bits least significant first, stop bit 1 (KR28.25-28).
  One bit is 2.4 us: 144 clocks at 60 MHz, 120 at 50 MHz.
- **Both directions run at the same time.** The tester does not wait for Keyer to finish sending, nor the reverse.

## Frame (KR28.4, .6, .9)
`sync, LEN, type, payload, CRC`. LEN counts type, payload and CRC: **2 to 62**. CRC-8, polynomial 0xD5, start value
0, most significant bit first, no final XOR, over type and payload only. Several-byte numbers go high byte first.
The source's own example: `C8 07 32 EE 13 13 01 66 06` (06 is the CRC of `32 EE 13 13 01 66`; the 66 is payload here).
Frames Keyer sends always start with sync 0xC8.

## Receiving
1. Accept as sync byte any of (KR28.5, .10): 00, 0E, 10, 12, 13, 14, 80, 90-97, C0, C2, C4, C8, CC, CE, EA-EE (hex).
   20-7F, 8A, B0, B2, CA, F0, F2 are never sent as a sync byte. Every other value is not a sync byte.
2. For each frame with a good sync byte and LEN 2..62, whatever its type and destination, put a **record** in the
   outbox: `LEN, type, payload bytes, status`, that is LEN + 1 bytes; status is 01 if the CRC is right, 00 if not.
   Sync and CRC bytes are not reported. Use one outbox, either thread's, for the whole run.
3. A LEN outside 2..62 (KR28.6) or a byte that is not a sync byte: the frame is discarded. Report nothing, answer
   nothing, and ignore the line until it is idle (rule 5), even if the ignored bytes look like a frame.
4. After a whole frame, with a right or wrong CRC, the next sync byte may follow with no idle time at all.
5. Idle time (sheet): inside a frame the tester leaves at most 24 us between characters (stop bit's end to next
   start bit). After a frame it damaged by rule 3, or cut short, it leaves at least 250 us. So a pause of up to
   24 us never ends a frame, and after 250 us of idle the receiver must be ready for a new sync byte.
6. A frame cut short (whole characters missing at its end): if LEN had arrived, complete the record to LEN + 1 bytes
   with filler of any value and status 00; if only the sync byte had arrived, report nothing.
7. The tester's bit rate is 416666 baud within 1 %, constant in a run.

## Answering
Only frames with a right CRC are answered or change anything. Types from 0x28 up have `destination, origin` first in
the payload (KR28.11). The reply goes to the request's origin (any address), from 0xC8 (inferred, KR28.30). Requests
may carry extra bytes after the fields shown; ignore them (KR28.8), but report them.

| Request (type and payload) | Reply (type and payload) |
|---|---|
| ping `28 dd oo`, dd = C8 or 00 (KR28.12) | `29 oo C8`, "Keyer" 00, `00 01 E2 40`, `00 00 05 14`, `00 02 01 03`, `01`, `00` |
| read `2C C8 oo 00 00` (root folder, KR28.16) | `2B oo C8 00 00`, `00 0B`, "ROOT" 00, `01 FF` |
| read `2C C8 oo 01 00` (parameter 1, KR28.18) | `2B oo C8 01 00`, `00 09`, "Mode" 00, "0;1;2;3" 00, `vv 00 03 00 00` |
| read `2C C8 oo nn 00`, nn = 02..FF (KR28.20) | `2B oo C8 nn 00`, `00 7F` (nothing after it: sheet) |
| write `2D C8 oo 01 vv`, vv = 00..03 (KR28.22) | `2D oo C8 01 vv` |

(`29`: name, serial number, hardware id, firmware id, number of parameters, version. `2B`: destination, origin,
parameter, chunks remaining, parent, type, then the entry.) `vv` in the read reply is the last value written with a
right CRC; 0 after reset. The strings are ASCII. A 28, 2C or 2D for another destination, and every other type, gets
no reply. Not sent: a read or write to destination 00, a chunk number other than 0, a write to another parameter or
of another value, one of these types without all its fields.

Whole frames, CRC computed with the source's table:
- `C8 04 28 00 EA 54` -> `C8 18 29 EA C8 4B 65 79 65 72 00 00 01 E2 40 00 00 05 14 00 02 01 03 01 00 B9`
- `C8 06 2C C8 EA 00 00 4F` -> `C8 0F 2B EA C8 00 00 00 0B 52 4F 4F 54 00 01 FF B1`
- `C8 06 2C C8 EA 01 00 44` -> `C8 1A 2B EA C8 01 00 00 09 4D 6F 64 65 00 30 3B 31 3B 32 3B 33 00 02 00 03 00 00 B2`
  (value 2)
- `C8 06 2C C8 EA 09 00 1C` -> `C8 08 2B EA C8 09 00 00 7F 23`; `C8 06 2D C8 EA 01 02 8D` -> `C8 06 2D EA C8 01 02 6F`
- the first request's record: `04 28 00 EA 01`; with a wrong CRC: `04 28 00 EA 00`.

The tester sends no new request until the reply to the last one has been heard; other frames keep coming meanwhile.

## Sending for the host
Thread 0's inbox carries frames to send: `LEN, type, payload` (LEN bytes in all, LEN 2..62, same LEN as on the
wire). Keyer adds sync and CRC: inbox `05 08 01 02 03` -> `C8 05 08 01 02 03 68`; inbox `02 55` -> `C8 02 55 E4`. The
host never gives type 29, 2B or 2D. It gives one frame or many at once, at any time from reset on; the bytes come
one per 64 clocks while the inbox (16 bytes) has room. Host frames go out in order. Frames never interleave.

## Limits on TX (all sheet; measured on the edges)
- TX is 0 from reset. It must go high within **100 us** of reset and stay high at least **24 us** before the first
  start bit.
- Every edge inside a character: within **120 ns** of a whole number of bit times (2.4 us) after its start edge. The
  next start bit: no earlier than 10 bit times after the last one, less 120 ns.
- Idle between two characters of a frame: at most **24 us**.
- A reply starts within **2 ms** of the end of its request's last stop bit, and not before that stop bit begins. This
  holds while the host keeps the inbox full, with frames of up to 64 bytes (1.54 ms): a waiting reply goes before
  the next host frame, and long frames cannot use the whole 24 us everywhere.
- A host frame starts within **100 us** of the later of: its first byte given to the inbox; the end of the frame
  before it on TX (a reply or a host frame); 124 us after reset. A reply that is waiting may go first.
- TX is high whenever nothing is sent, and at the end of the run.

## What the judge does
RX is high from reset; the first start bit comes at least 200 us after it. Runs of 9 to 20 ms at 60 and at 50 MHz: 19 to 45 frames
each, random payloads, LEN from 2 to 62, all sync bytes, all requests, with and without idle time; continuous
traffic both ways; the tester 1 % slow and 1 % fast; damaged frames (one wrong bit in payload or CRC, or a
CRC over the wrong bytes or by another polynomial; bad LEN; bad sync; cut short), with good ones behind them. A damaged LEN is never another valid LEN. A run ends at least
500 us after the last frame. The outbox is emptied at once, except in one short run (2.9 ms, 60 MHz, 37 record bytes, 15 inbox
bytes there from the start) where the host needs up to 2000 clocks a byte. TX is also read by sigrok's UART decoder.

## Rules for the file
- The file is `crsf.s`; `.equ CLK_HZ, 60000000`, all timing derived from `CLK_HZ`. It assembles with
  `keyerasm -D CLK_HZ=60000000` and `=50000000`. `--check-timing` (as the file is, and with each of these) exits 0
  with no LATE, UNBOUNDED or LIMIT line, even a waived one (waived WAITS lines are allowed).
- One tile, both threads allowed; the host starts thread 0 only. At most 256 words if it fits, up to 512 allowed
  (tile 0).
