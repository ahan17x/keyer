# Task: `localtalk`, a node on a LocalTalk link (LLAP), sending and receiving

Write `localtalk.s`. Keyer is one node of an AppleTalk LocalTalk link: SDLC frames in FM-0 at
230.4 kbit/s. It sends its host's packets with the RTS/CTS dialog and answers and receives what
other nodes send it. (KR23.n) names a fact from Inside AppleTalk, 2nd edition; "sheet" marks a
choice of this task sheet where the book gives no number.

## Rules for the file
- `.equ CLK_HZ, 60000000`, all timing derived from it; it must assemble with `keyerasm -D CLK_HZ=60000000`
  and `=50000000`. `--check-timing` (no -D, and 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT
  line, even a waived one (waived WAITS lines are allowed).
- `.equ NODE_ID, 0x2A`: this node's address. The judge also assembles with `-D NODE_ID=n`, n = 1 to 254.
- One tile, both threads allowed, thread 0 started by the host. At most 256 words if it fits, up to 512 allowed.
- The short RTL run is at 40 MHz (`-D CLK_HZ=40000000`, 173.6 cycles a bit); the other runs are at 60 and 50 MHz.

## Pins (logic side of an RS-422 transceiver outside the chip; it makes the balanced levels)
- `uo5` (21) TXD: the level driven. `uo6` (22) TXEN: 1 = the driver is on. TXD does not matter while TXEN is 0.
- `ui3` (11) RXD: the line. It shows a sending node's level, also your own (TXD while TXEN is 1, one cycle
  late), and reads 1 while no driver is on (sheet, KR23.27), so a driver going off can add a last rise.
- After reset TXEN = 0, RXD goes to 1 in the first cycle and the line is quiet; a peer's first edge comes no
  sooner than 60 us after reset.

## Line code and frame
- FM-0: a bit cell is 1/230400 s (4.34 us). The line changes at the start of every cell; a 0 also changes in
  the middle of its cell, a 1 does not (KR23.2, .3). Either level may come first.
- Frame: at least 2 flags 01111110 (no shared zeros), packet, FCS (2 bytes), 1 flag, then an abort sequence of
  12 to 18 ones; then the driver goes off (KR23.4, .5, .6). Bytes go least significant bit first (KR23.9).
- Stuffing: between the flags, FCS included, a 0 is inserted after every five 1s; the receiver drops it (KR23.7, .25).
- FCS: x^16+x^12+x^5+1, preset to ones, over the packet, sent complemented, x^15 first (KR23.8). In the usual
  LSB-first form: c = 0xFFFF; for each bit c = (c >> 1) ^ (0x8408 if (c ^ bit) & 1 else 0); send ~c, low byte
  first. A receiver that runs the FCS through too ends with c = 0xF0B8 (the book's 0001110100001111, KR23.10).
- Packet: destination, source, type, then for data packets a data field of 2 to 600 bytes, whose first two
  bytes hold its own length in their low ten bits, most significant byte first, the two included. The six bits
  above are the client's: carry them, do not count them (KR23.13).
- Types: 0x01-0x7F data; 0x81 ENQ, 0x82 ACK, 0x84 RTS, 0x85 CTS, which have no data field (KR23.12).
- Synchronization pulse: the driver on for at least 1 bit time, then off for more than 2 bit times (KR23.16).
  Yours: TXD = 0 all through it, 1 to 4 bit times long (sheet). It must precede every RTS and may precede
  your other frames (KR23.23). Peers send it before RTS and ENQ and sometimes before CTS and data.

Examples (made by the judge's encoder; the book prints none):
- RTS to 2A from 17: `2A 17 84`, FCS bytes `38 AC`; line bits between the flags, first to last:
  `0101010011101000001000010001110000110101`
- CTS to 17 from 2A: `17 2A 85`, FCS bytes `BA C2`.
- Data 2A to 47, type 02, data `00 06 DE AD BE EF`: `47 2A 02 00 06 DE AD BE EF`, FCS bytes `73 3B`; between the flags
  `1110001001010100010000000000000001100000011110111011010101111100111110011111000111011011100`

## Receiving
- A good frame to NODE_ID: RTS is answered by a CTS, ENQ by an ACK, each `source of the request, NODE_ID, type`
  (KR23.21). ENQ often has source = destination. Never answer a broadcast (destination FF).
- The answer's destination byte ends less than 200 us after the end of the frame it answers, preamble and any
  pulse included (KR23.15). Do not turn the driver on before that frame is over: it ends at most one bit
  time after its last cell edge, so wait for 1.5 bit times without a transition.
- Data packets to NODE_ID or FF go to the outbox whether or not an RTS came before, as a record: the packet
  and its two FCS bytes as they come (0x7E sent as 7D 5E, 0x7D as 7D 5D), then `7E 01`, or `7E 00` if the
  packet is bad: wrong FCS, shorter than 5 or longer than 603 bytes, or broken off (seven or more 1s) (KR23.20).
  In a bad record the bytes before the 7E are not compared. The third byte decides that a frame is data; a
  frame that is not data or not for you gives no record.
- Discard without a word: a control frame with a wrong FCS, other addresses, other types from 0x80 up, and a
  CTS or ACK you did not ask for (KR23.12, .20). After any of these, or a CTS whose data never comes, go on as before.

## Sending
The host puts packets in thread 0's inbox, one after another: destination, type, data field (you add the source and
the FCS; the length field says where the packet ends). The host refills the inbox much faster than the line. For
each packet, L = 0 (KR23.17):
1. Wait until the line has been idle for 400 us (KR23.14), then n more slots of 100 us, n random, 0 <= n < L
   (0 if L = 0). Any activity on the line starts this step again, with L at least 2 (KR23.22).
2. Pulse and RTS. The RTS destination byte ends less than 200 us after the pulse begins (KR23.24).
3. Destination not FF: if a good CTS for you arrives, send the data; its destination byte ends less than 200 us
   after the CTS ends (KR23.15). A peer's CTS destination byte ends within 190 us of your RTS's end.
   Destination FF: if the line stays quiet for 200 us, send the data 200 to 400 us after the RTS ended (KR23.19).
4. No CTS, a damaged one, or for FF any activity: the attempt failed. L = 2L, at least 2, at most 16; go to 1.
   A pulse alone is no failure when you wait for a CTS. After exactly 32 failed attempts give up: take the rest
   of the packet out of the inbox and go on with the next (KR23.18).
Then put the result in an outbox: `7E 10` sent, `7E 11` given up. Received records and results may share an outbox
or use one each (each kind always the same one); a record is never cut by another. Receiving goes on while a
packet waits: during step 1 you must still answer an RTS or ENQ and take data. Not asked for: choosing NODE_ID by ENQ,
the two history bytes, a limit on deferrals.

## Limits the judge measures (on TXD and TXEN)
- Each edge 0.5 or 1 bit time after the start of its cell, to 0.06 bit; mean bit time of a frame within 1% (sheet).
  No other edge while TXEN is 1, but TXEN may be on up to 2 bit times, at a steady level, before the first flag.
- 12 to 18 bit times from the end of the closing flag to TXEN's fall, to 0.25.
- "Idle" runs from the last transition on RXD, or your own TXEN fall, to TXEN's rise for the pulse: at least 400 us
  before every RTS, and at most 700 us + 100 us x (M - 1), M = 2^(c+1) up to 16 after c failed attempts (sheet; it
  leaves 200 us to miss the CTS and 100 us to spare; before a first RTS after reset count from reset). In the run
  where no peer speaks at all M = 2^c. There the waits before the 31 repeats must differ by whole slots of 100 us
  (to 8 us) and take at least 5 different values.
- A peer's dialog may begin just as yours does: driving on up to 20 us into its pulse is no fault (the peer then
  stops); later than that is.

## The peers
Their bit time is within 0.5% of nominal and each edge within 200 ns of its place (sheet; the book gives no
tolerance, KR23.26 is unverified, and so is the quiet line's level, KR23.27). 2 to 4 flags; the first may
lack its first edge. An answer starts 10 us or more after your frame. They keep 400 us between dialogs, also talk to
each other, and send the damaged frames named above.

## What the judge does
Runs at 60 and 50 MHz: packets out, packets in, both at once, 600-byte packets each way, peers talking while you
wait, nobody answering (32 attempts), and errors. It decodes TXD and TXEN from their edges alone, and compares frames,
answers and outbox records with what was sent. A run ends 1.2 ms after everything is done (the RTL run at 3.85 ms
from reset); a result or record must be out 100 us after its frame ends, and nothing else may be sent.
