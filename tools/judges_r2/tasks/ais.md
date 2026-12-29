# R2-32 `ais`: an AIS base station's data link on one VHF channel

Write `ais.s` for Keyer: one AIS station (Recommendation ITU-R M.1371-5, Annex 2) between a host
and the modem of one channel. It hears the other stations' bursts, checks them and hands them to
the host; it answers messages addressed to it with the standard's acknowledgement; it sends the
host's messages. All its bursts go out in its own reserved slots (FATDMA, for base stations),
which a pin marks. Ids in brackets are rows of the judge's facts.

## Pins (logic; the GMSK modulator, demodulator and RF stage are outside)

| Pin | Name | Direction | Meaning |
|---|---|---|---|
| ui3 (11) | RXD | in | NRZI signal from the demodulator |
| ui4 (12) | SLOT | in | rising edge = start of a slot this station owns; stays high 1 ms |
| uo5 (21) | TXD | out | NRZI signal to the modulator |
| uo6 (22) | PTT | out | 1 = RF power on |

## On the air

- 9600 bit/s +- 50 ppm [KR32.1]. NRZI: a 0 is a change of level at the start of the bit, a 1 is
  no change; polarity carries nothing [KR32.2].
- A burst [KR32.3 to KR32.8], in the order sent: training sequence, 24 bits alternating 0 and 1,
  beginning with either; start flag `01111110`; data; FCS, 16 bits; end flag `01111110`. One
  burst has one start and one end flag.
- Data are whole octets, each sent least significant bit first [KR32.13].
- Bit stuffing: after five 1s in a row in data and FCS (the last five bits of the FCS too) a 0 is
  inserted; the receiver removes it. Not in the training sequence or the flags [KR32.5].
- FCS over the data octets only, before stuffing: x^16 + x^12 + x^5 + 1, register preset to ones,
  ones complement sent, highest term first [KR32.7, KR32.8]. In the usual form: `crc = 0xFFFF`;
  for each bit in the order sent `crc = (crc >> 1) ^ (0x8408 if (crc ^ bit) & 1 else 0)`; send
  `~crc`, low octet first, each octet least significant bit first. A receiver that runs the FCS
  through the same register ends at 0xF0B8. (Details from ITU-T X.25; that ISO/IEC 13239, which
  M.1371 names, has the same is unverified: it is not free.)
- Frames as sent, first bit first, inserted 0 in brackets (X.25 Appendix I [KR32.8]): octets 03
  3F: `01111110 11000000 11111(0)100 11011010 00110111 01111110`; octets 01 3F: `01111110
  10000000 11111(0)100 11010111 11(0)111011 01111110`.

## Receiving

- Take every frame between flags, whoever it is for: 7 to 126 data octets (longest message: 1008
  bits [KR32.16]).
- Give each good frame to the host as a record in thread 0's outbox: the octets in the order
  received, **the two FCS octets included**, then `10 03` (hex). An octet 10 inside the record is
  written `10 10`. The memory cannot hold a long frame, so send octets as they come; if the FCS
  turns out wrong, or the frame is broken off, end the record with `10 04`: the host throws it
  away. Records ended `10 04` may come at any time, empty ones too; after `10` only 10, 03 and 04
  are allowed. A good record is complete within 2 ms of the end of the end flag.
- A frame with a wrong FCS has no other effect [KR32.14]: no good record, no acknowledgement; a
  message or acknowledgement already waiting is still sent.
- Seven or more 1s in a row end a frame as broken off [KR32.15].
- What RXD does: incoming edges lie within 5 us of the sender's bit grid, whose rate is within 50
  ppm (5 us is this sheet's figure). Between bursts RXD is steady at either level, or noise:
  pulses of 30 us to 1 ms, which can look like flags and data. A burst may stop in the middle;
  RXD is then steady.

## Acknowledging [KR32.17 to KR32.20]

- Fields are most significant bit first, packed into octets from the first.
- Messages 6 and 12: ID (6 bits), repeat (2), source MMSI (30), sequence number (2), destination
  MMSI (30), retransmit flag (1), spare (1), then data.
- Acknowledgement, 72 bits: ID (6 bits; **7 answers 6, 13 answers 12**), repeat 0 (2), own MMSI
  (30), spare 0 (2), source MMSI of the message (30), its sequence number (2).
- Acknowledge every good Message 6 or 12 whose destination is this station's own MMSI, whatever its
  other fields hold; nothing else. The acknowledgement goes out in the first own slot after the
  message, before any waiting host message. The judge sends no second message to acknowledge
  before that slot. The own MMSI is `.equ MMSI, 2320001` in `ais.s`; the judge also assembles
  with `-D MMSI=...` (up to 30 bits).

Example: `18 32 65 7F 22 00 8D 9A 04 10 FF` (Message 6 from 211378120, sequence 2, to 2320001;
FCS octets EB D7) gives the outbox bytes `18 32 65 7F 22 00 8D 9A 04 10 10 FF EB D7 10 03` and
the burst data `1C 00 8D 9A 04 32 65 7F 22` (FCS octets 6A DD).

## Sending

- Host message: one length byte L (7 to 126), then L data octets, into thread 0's inbox; send
  them unchanged. The judge fills the inbox as fast as it has room and may queue several
  messages; they go out in order, one per own slot. The first byte of a message never comes
  within 1 ms of a SLOT edge.
- At each rising edge of SLOT send one burst: the acknowledgement if one waits, else the next
  host message, else nothing (PTT and TXD do not move). The marked time is long enough for the
  burst (up to five slots of 26.67 ms [KR32.9]).
- Times from the rising edge of SLOT, at the pads: PTT rises 0 to 52 us after it; the training
  sequence starts at 0.833 ms and the start flag at 3.333 ms, each +- 52 us [KR32.10, KR32.12]
  (measured on the start flag).
- One bit period between 9600 bit/s - 50 ppm and + 50 ppm must fit the whole burst with every TXD
  edge within 0.5 us (or 3 clock cycles if that is more) of the bit grid. At 50 MHz a bit is
  5208.33 cycles; 5208 is 64 ppm off and fails on a long burst (three bits are 15625 cycles). The
  chip clock is exact.
- PTT falls 104 to 1104 us after TXD's last edge, which starts the end flag's last bit [KR32.11].
- TXD changes only while PTT is high, first with the first 0 of the training sequence, last with
  the last bit of the end flag.
- RXD is steady from 0.5 ms before SLOT rises (1 ms after noise or a cut burst) until 1 ms after
  your end flag. Another station's burst may end 0.5 ms before your slot, and one may start 1 ms
  after your end flag. Two own slots with bursts leave at least 1.5 ms between them.

## Firmware rules

- `.equ CLK_HZ, 60000000`, all timing derived from `CLK_HZ`. It must assemble with `keyerasm -D
  CLK_HZ=60000000`, `=50000000` and `=2400000`. `--check-timing` (no -D, 60 and 50 MHz) exits 0
  with no LATE, UNBOUNDED or LIMIT line, even a waived one; waived WAITS lines are allowed.
- One tile, both threads allowed, the host starts thread 0. At most 256 words if it fits; up to
  512 are allowed (tile 0 only).

## What the judge does

It plays the other stations, SLOT and the host, records the pads and decodes TXD from its edges.
Runs begin at reset: `uo` pins are 0, RXD is 0 for 1 ms and SLOT for 2 ms. The long runs, 0.6 to 1.2 s of air time with messages of all lengths, noise, damaged bursts
and near-miss addresses, and the RTL run (66 ms) use CLK_HZ = 2400000 (250 cycles a bit, the wire
timing unchanged). At 60 and 50 MHz: one message and its acknowledgement (56 ms), and one host
message (up to five slots, 140 ms).
