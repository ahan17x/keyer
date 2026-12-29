# Task R2-39 `knx_tp`: a KNX TP1 link-layer device

Write `knx_tp.s`: the chip is one device on a KNX TP1 bus (9600 bit/s). It receives every telegram, acknowledges those
addressed to it, and sends the host's telegrams with collision avoidance. A transceiver outside the chip (such as the
NCN5120 in analog mode) makes the levels; all bit coding is yours (KR39.4).

## Pins

| Pin | Direction | Meaning (KR39.5) |
|---|---|---|
| uo5 (21) `TX` | out | 1 = the transmitter pulls the bus down (active pulse), 0 = off. 0 at reset |
| ui3 (11) `RX` | in | 1 = an active pulse is on the bus, from any device, **your own included** (your pulse shows 0 to 2 us late), else 0 |

Edges are clean, no spikes. Leave the other pins alone.

## The wire

- Bit time T: 104 us (KR39.1) to 1/9600 s = 104.167 us (KR39.2); use a value in that range, the other devices do too.
  A **0** is an active pulse of 35 us from the start of the bit, a **1** is no pulse (KR39.3). The bus is wired: 0
  wins.
- Character, 13 T (KR39.6): start bit 0, D0 to D7 (LSB first), even parity (the 9 bits hold an even number of ones),
  stop bit 1, 2 T pause. Inside a telegram the next start bit falls exactly 13 T after the last one.
- Telegram, 8 to 23 characters (KR39.8, KR39.9): control; source high, low; destination high, low; an octet with bit 7
  = 1 for a group destination, 0 for an individual one, bits 6:4 hop count (pass it through), bits 3:0 = L; then L + 1
  data octets; check octet. 8 + L characters in all.
- Check octet: NOT of the XOR of all octets before it (KR39.10).
- Control octet `10R1PP00` (KR39.7): R = 0 for a repeat, PP priority. A telegram whose control octet does not match
  (octet AND D3h is not 90h) is **refused**: ignore everything until the bus is silent, answer nothing, report
  nothing. An extended telegram (KR39.18) may carry a whole standard one inside it.
- A telegram ends when no start bit follows 13 T after the last one, **not** when L says so. Pick a threshold between
  14 T and 24 T after the last start edge.
- Acknowledgement: one character, start edge 26 T after the start edge of the telegram's last character, that is 15 T
  after its stop bit (KR39.15). ACK `CC`, NACK `0C`, BUSY `C0` (KR39.14).

Examples recorded by the KNX Association (KR39.11), check octet last: `B0 11 FA 11 02 60 80 57`, its repeat `90 11 FA
11 02 60 80 77`, `B0 11 FA 00 00 E1 01 00 44` (group 0/0), `B0 11 02 11 FA 63 43 40 00 12 C5`. On the bus 11h is the
bits 0 1 0 0 0 1 0 0 0 0 1: pulses in bits 0, 2, 3, 4, 6, 7, 8, 9.

## Receiving (KR39.16)

- A telegram has a **frame error** if any character has a wrong parity or a stop bit of 0, the check octet is wrong,
  or the count is not 8 + L (it may be too short or too long). Judge the octets as they were received.
- It is **addressed** to you if at least 6 characters came and bit 7 of the sixth is 1 (any group), or it is 0 and the
  destination is your own address.
- Addressed: send NACK if it has a frame error, else BUSY in busy mode, else ACK. Not addressed: send nothing. Send
  all of your acknowledgement even if others acknowledge at the same time (KR39.14).
- An acknowledgement of another device after a telegram is not a telegram.

## Sending

- Start when the bus has been idle for 50 T, counted from the end of the stop bit of the last character on it, yours
  or another's: 61 T after its start edge (KR39.12). If R = 1 and PP is 01 or 11 (control AND 24h = 24h), wait 53 T
  (KR39.13). If your last telegram was answered BUSY, wait 150 T (KR39.19); no other telegram comes in between. After
  reset count from the start of the run.
- If another telegram starts first, receive it and send yours after it.
- Listen while you send. If you send a 1 and RX shows a pulse in that bit, you have **lost** (KR39.22): no more pulses
  from the next bit on, and receive the rest as any other telegram, answer included. The other device starts each
  character 0 to 10 us after yours (KR39.23), so its pulse covers 10 to 35 us of the bit for certain. One that loses
  to you stops.
- Then read the answer: it starts 26 T after your last start edge, give or take 10 us. `CC` is ACK, `0C` NACK, `C0`
  and `00` BUSY (KR39.17); wrong parity, any other value, or no start by 30 T (KR39.20) is "none".

## Host interface (thread 0's inbox and outbox; leave thread 1's empty)

- First 3 bytes: own address high, low, mode (bit 0: busy mode; other bits 0).
- Then requests: n (7 to 22), then the n octets of a telegram from the control octet on, **without** the check octet,
  which you add. n = 7 + L.
- The bytes of a request come 64 cycles apart while the inbox has room. The host makes the next request only after the
  end record of the last one. It repeats by itself (R = 0, up to 3 times) after NACK, BUSY or none, and asks again
  after a lost one: you have no data memory to keep 23 octets.
- For every telegram on the bus that is not refused, yours included, push: for each octet as heard on RX, check octet
  included, the two bytes `00`, octet; then one end byte: `80` + `40` if you sent it whole + `20` frame error
  (received ones) + `10` if you began to send, lost, and this is what came instead + the answer you sent or got: 0
  none, 1 ACK, 2 NACK, 3 BUSY. A lost request is used up: throw the rest of its octets away.
- The end byte comes at most 61 T after the start edge of the telegram's last character. The host empties the outbox
  within 2000 cycles a byte.

## Limits the judge checks

| What | Limit |
|---|---|
| Active pulse | 35 us +/- 3 us (margin: unverified, KR39.24) |
| Pulse of bit k in a character, from its start edge | k x 104 - 3 us to k x 104.167 + 3 us |
| Start edge to start edge in your telegram | 1349 to 1357.2 us (13 T, same margin) |
| Your acknowledgement, from the last start edge on RX | 2694 to 2718.3 us (26 T +/- 10 us) |
| Your telegram, lower limit | the idle time above with T = 104 us, less 3 us |
| Your telegram, upper limit (unverified, KR39.25) | the later of idle time + 1 T and request in the inbox + 2 T; the first one after reset: idle time + 2 T; plus 3 us |

## The judge

Other devices and the host are models. They send telegrams of every length to you, to groups and to others (each with
or without another device's acknowledgement), refused and faulty ones (parity, data bits, check octet, stop bit, wrong
L, missing characters), answer yours in every way above, start just before you or together with you, and ask for
telegrams while others are on the bus. The judge reads the bus from the recorded pins alone and compares it, and your
records, with what the rules demand. An edited copy of the recording must fail.

- The recording starts at reset. The bus is idle; another device's first telegram may start 10 T after it, and a
  request may be in the inbox from the start. A run lasts until its last telegram is over: 0.02 to 1 s.
- Runs are at 60 and 50 MHz, long ones and the RTL run at `CLK_HZ=3000000` with the wire timing unchanged: 156 slots a
  bit for each thread. There use a bit of 312 cycles (104.0 us); 313 is outside the range of T.

## Rules

- `.equ CLK_HZ, 60000000`; derive all timing from `CLK_HZ`. It must assemble with `keyerasm -D CLK_HZ=60000000`,
  `=50000000` and `=3000000`.
- `--check-timing` (no -D, 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line, even a waived one; waived
  WAITS lines are allowed.
- One tile, both threads allowed, the host starts thread 0. At most 256 words if it fits (then it runs on any tile),
  up to 512 allowed (tile 0 only).
