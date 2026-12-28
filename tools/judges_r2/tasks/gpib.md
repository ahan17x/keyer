# R2-13 `gpib`: an IEEE 488 (GPIB) talker and listener

Keyer is a **device** on the bus (codes SH1 AH1 T6 L4 SR1 DC1 DT1, and RL0 PP0 C0 [KR13.27]):
addressed by a controller, it receives data, sends data, requests service, answers a serial poll,
and reports device clear and trigger. The judge plays the controller, a second device and the
transceivers, on the pins. Bytes move by handshake; there is no bit rate. A bus line is **true
when low** [KR13.2], and low if any device pulls.

## Pins (transceivers outside the chip make the levels)

| Pins | Line | Meaning at the pin |
|---|---|---|
| uio0..uio7 (0..7) | DIO1..DIO8 | bus level, both ways: low = 1. DIO8 is the top bit; byte 0x69 is `H L L H L H H L` on DIO8..DIO1 [KR13.3] |
| ui3 (11), ui4 (12) | ATN, IFC | bus level: 0 = true |
| ui5 (13), ui6 (14), ui7 (15) | DAV, NRFD, NDAC | bus level, your own pull included: 0 = true |
| uo2 (18), uo3 (19), uo4 (20) | DAV, NRFD, NDAC | to inverting drivers: **1 = true** (line pulled low), 0 = released |
| uo5 (21), uo6 (22) | EOI, SRQ | the same: 1 = true |
| uo7 (23) | TE | direction of the transceivers [KR13.4, KR13.5] |

TE = 1 (only as a talker with ATN false): your DIO, DAV and EOI reach the bus, your NRFD and NDAC
do not (preset them as you like); drive all eight uio pins. TE = 0: your NRFD and NDAC reach the
bus, DAV and EOI do not, and the transceiver drives the uio pins: yours must be inputs, except for
up to 200 ns at a time around a change of TE. (So one write, TE = 0, gets a talker off the bus.)
SRQ always reaches the bus. REN and incoming EOI are not connected: no remote/local, no parallel
poll, and a listener does not learn which byte was the last. At reset every uo pin is 0: nothing
on the bus. In the first 4 cycles after the start all inputs still read 0.

## Handshakes

**Acceptor** [KR13.8]: commands while ATN is true (every device, always), data while ATN is false
and you are a listener. (1) Not ready: NRFD and NDAC true. (2) Ready, only with DAV false: release
NRFD. (3) DAV goes true: NRFD true, take the byte. (4) Release NDAC. (5) DAV goes false: NDAC
true, back to (1). Never both released at once in either mode, also when you pass from commands to
listening. Neither a command nor a listener: both released.

**Source** [KR13.9]: put the byte (and EOI) out; wait **T1 = 2 us or more** after the last change
of DIO, EOI or TE [KR13.19]; wait until NDAC is true and NRFD is false; DAV true; hold everything
until NDAC is false; DAV false. NRFD and NDAC both false means nobody listens: DAV must stay
false, for as long as that lasts.

**Limits**, checked at 60 and 50 MHz:

- ATN goes true, in any state, even with the outbox full: within **200 ns** (12 cycles at 60 MHz,
  10 at 50, counted from the pin change to your pin change) TE is 0 and NDAC true [KR13.20]; TE
  stays 0 until ATN is false.
- IFC true: within **100 us** you are neither talker nor listener and out of serial poll mode;
  with ATN false, TE is 0 and NRFD and NDAC are released [KR13.21, KR13.23]. With ATN true the
  command handshake lines stay as in (1) to (5). IFC lasts 120 us. SRQ, status and unsent data are
  kept.
- The judge's own patience, not the source's: 5 us after ATN goes false, NRFD and NDAC are
  released unless you listen; any step you owe (ready, accept, next DAV, DAV release) comes within
  100 us (200 us for a new message's first byte).

The judge's controller changes ATN only 2 us or more after DAV went false; ATN false lasts 10 us
or more; it sends its first byte 2.5 us or more after ATN goes true, or 5 us or more after ATN
goes false; DIO is valid 2 us before DAV and garbage from one cycle after DAV goes false. While
you talk it sets ATN or IFC only when your DAV is false and cannot go true (NRFD held true, or
nobody listens).

## Commands (ATN true). Ignore DIO8, which is random [KR13.12]

A is your address, 0 to 30. TAG = 0x40 to 0x5F.

| Code | Name | Action [KR13.10, KR13.11, KR13.13 to KR13.16] |
|---|---|---|
| 0x20+A | my listen address | listener; no longer talker |
| 0x3F | unlisten | no longer listener (a talker stays talker) |
| 0x40+A | my talk address | talker; no longer listener |
| other TAG, 0x5F too | other talk address, untalk | no longer talker (a listener stays listener) |
| 0x18, 0x19 | SPE, SPD | serial poll mode on, off |
| 0x14; 0x04, 0x08 | DCL; SDC, GET | report it; SDC and GET only if you are a listener now |
| anything else | | accept it, no effect (0x01 0x05 0x09 0x11 0x15, other listen addresses, 0x60 to 0x7F) |

**Talker, ATN false, not in serial poll mode**: send the host's message bytes; EOI is true with
the last byte of each message and false with every other [KR13.24]. No byte from the host yet:
wait, DAV false. If ATN or IFC goes true before a byte's DAV, that byte is sent first next time
you talk: none lost or sent twice [KR13.26]. Messages may be interrupted at any byte, also for a
poll.

**Talker, ATN false, serial poll mode**: send the status byte once, EOI false [KR13.25]. SRQ, if
true, stays true until ATN goes false here, and is false before this byte's DAV [KR13.17]. Bit 6
(DIO7, RQS) of the byte says whether you were requesting service; once the byte is accepted, bit 6
of your status becomes 0 [KR13.18], the other bits stay.

## Host

Thread 0's **inbox**: first your address byte, then records, handled in order: `0x01 n d1..dn`, a
message to talk (n = 1 to 255), and `0x02 s`, the status byte: s is what a poll reads, and SRQ
becomes its bit 6 (1 requests service, 0 withdraws it). Take records when ATN is false and you are
neither a listener nor in serial poll mode; a status record then acts within 100 us. A record
behind a message waits until the message's last byte is accepted. A message may be longer than the
inbox, and its bytes may come 40 us apart (one run).

Thread 0's **outbox**: two bytes an event, in bus order: `0x01 d`, data byte heard; `0x02 c`,
command 0x04, 0x08 or 0x14 (DIO8 as 0); `0x03 s`, status byte accepted by the controller, as sent.
Nothing else, nothing in thread 1's outbox. In one run the host does not read for 1.5 ms: hold off
the bus and lose nothing [KR13.28]; there the judge waits 2.5 ms for a step. Address 25 (0x19)
example: listen 0x39 `9`, talk 0x59 `Y` [KR13.30].

## Rules

- File `gpib.s`, `.equ CLK_HZ, 60000000`, all timing derived from `CLK_HZ`; it assembles with
  `keyerasm -D CLK_HZ=60000000` and `=50000000`; `--check-timing` (at 60 and 50 MHz, no other -D)
  exits 0 with no LATE, UNBOUNDED or LIMIT line, even waived (waived WAITS lines are allowed).
- One tile, both threads allowed, thread 0 started by the host; 256 words if it fits, else 512.
- The recording starts at reset; the bus is idle until IFC comes 200 us later. Runs last 1 to 5
  ms, 60 ms at most. One of 90,000 cycles also runs on the RTL: its 16 inbox bytes are loaded
  before the start, and the host takes up to 2000 cycles to fetch a byte.
- The judge decodes the bus from the pin edges, compares it with what both sides sent and with
  your outbox, and checks every limit and handshake rule above on the edges.
