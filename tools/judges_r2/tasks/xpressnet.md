# R2-26 `xpressnet`: a Lenz XpressNet device

XpressNet is the RS-485 bus between a model railway's command station and its hand controllers and computer interfaces.
**Keyer is a device on that bus**, in the place of a computer interface: it sends the host's requests when the station gives
it a window, acknowledges when asked, and passes every message for it or for all to the host. The judge plays the station, the
other devices and the host. (KR26.n are the judge's fact ids. "Judge's own": not in the specification.) A transceiver outside
the chip makes the RS-485 levels.

## Pins

| Pin | Index | Meaning |
|---|---|---|
| ui3 | 11 | `RXD`, receiver output: 1 is idle and mark (A above B, KR26.18). The transceiver switches it off while DE is 1, and it then reads 1 |
| uo5 | 21 | `TXD`, driver input, same sense |
| uo6 | 22 | `DE`, driver enable: 1 puts TXD on the bus, 0 releases the bus |

All `uo` pins are 0 after reset: DE = 0 is right, but TXD must be 1 before DE rises. RXD is 1 from the first cycle (the pin
synchroniser still shows 0 for the first few cycles). The first character comes 300 us or more after the start.

## Characters

- 62.5 kbit/s: a bit is 16 us (KR26.1). A character is 11 bits: start bit 0, nine data bits, stop bit 1, no parity bit
  (KR26.2). Bits 0 to 7 of the byte go first, lowest first, then the **ninth bit** (KR26.15).
- From the station, ninth bit 1 marks a **call byte**, 0 any other byte. A device always sends ninth bit 0 (KR26.3).
- The station's bit time is 16 us within +-1.5 % (KR26.17), so its call byte can last up to 178.64 us. Its characters may
  follow each other with no gap at all, also from one message into the next call byte. Its stop bits are always right.

## Calls

A call byte is `P k k A A A A A`: A is the device address, 1 to 31, and P makes the number of ones in the byte even (KR26.4).
With ga the address (KR26.5):

| kk | Without P | Call | What follows |
|---|---|---|---|
| 10 | 0x40 + ga | Normal inquiry: ga's window | the device's request, or nothing |
| 00 | 0x00 + ga | Request Acknowledgement: ga's window | the device must send `20 20` |
| 11 | 0x60 + ga | message for ga | a packet |
| 01 | 0x20 + ga | reserved | nothing; ignore it |
| 11, address 0 | call byte 0x60 | message for all (broadcast) | a packet |
| 01, address 0 | call byte 0xA0 | feedback message for all | a packet |

A call byte with an odd number of ones, or for another address, is not for this device: answer nothing, report nothing, and
ignore what follows. Characters with ninth bit 0 count only inside a message for this device or for all; others (other
devices' requests, other devices' messages) are ignored, whatever their value: the judge sends this device's own call bytes as
such data.

## Packets

Header, 0 to 15 data bytes, X-Or byte. The header's low four bits are the number N of data bytes. The X-Or byte is the
exclusive or of the header and all data bytes; the call byte is not in it (KR26.6). Examples from the specification (KR26.20
to .22), after the call byte where there is one:

- to all: `60` then `61 01 60` (normal operation resumed), `60` then `81 00 81` (emergency stop); to one device: `61 80 E1`
  (transfer error);
- from a device: `21 24 05` (status request), `80 80` (stop all, N = 0), `21 81 A0` (resume), `20 20` (acknowledgement).

## Host interface

**Inbox of thread 0.** First byte: the address ga, 1 to 31. Then requests, one after another, each the header and its N data
bytes **without** the X-Or byte, which the firmware adds. Any header, any N from 0 to 15, any data. The host writes at most 3
us apart while there is room, and may write more requests later.

**Outbox** (of thread 0 or of thread 1, the other stays empty). Pairs of bytes, tag then value, for each message for this
device or for all:

| Tag | Value |
|---|---|
| 1 | the call byte as received (P included) |
| 0 | each byte of the packet as received: header, data, X-Or byte |
| 2 | the end: 0 the X-Or is right; 1 it is wrong; 2 the message was cut |

A message with a wrong X-Or must be discarded (KR26.13); end value 1 tells the host to do that, so the bytes may be passed on
as they come. If a character with ninth bit 1 arrives before the X-Or byte, the message is cut: report `2 2`, then treat that
character as the call byte it is, whoever it calls (KR26.16). It can come right after the message's own call byte. Time alone
never ends a message. A wrong N needs nothing special: N counts as received. Example: `60 61 01 60` gives `01 60 00 61 00 01
00 60 02 00`. The end pair is out at most 500 us after the stop bit of the character that ended the message (judge's own).
Nothing else is written.

## Windows

- **Normal inquiry:** send the oldest request, one per window (KR26.10). A request whose first byte was in the inbox 100 us
  before the call byte's start bit must go out in that window. With no request, DE stays 0.
- **Request Acknowledgement:** send `20 20`, every time, also with requests waiting; those keep their place. The station asks
  after it read a request wrong: it sends `61 80 E1`, then the call (KR26.12). Do not repeat the request yourself; the host
  decides.
- The first start bit falls **0 to 80 us after the end of the call byte's stop bit** (KR26.9; elsewhere the specification
  allows a device 110 us, the judge does not). DE rises no earlier than that end, and no later than the start bit. The bus
  must not see a 0 from this device before its start bit.
- Between two characters: 0 to 80 us idle after the full stop bit (KR26.9).
- DE stays 1 through the transmission and falls 0 to 32 us after the end of the last stop bit (judge's own).
- Every edge inside a character is within 0.32 us of its place on the 16 us grid that starts at the start bit's edge; a stop
  bit is at most 0.32 us short, and DE falls at most that much early (judge's own).
- The station goes on 48 us or more after the device's last stop bit, or 120 us after a call that got no answer. Two inquiries
  may end 400 us apart (KR26.11).

## Rules

- The file is `xpressnet.s`, with `.equ CLK_HZ, 60000000` and all timing derived from `CLK_HZ`. It must assemble with
  `keyerasm -D CLK_HZ=60000000`, `=50000000` and `=24000000`. `--check-timing` at 60 and 50 MHz exits 0 with no LATE,
  UNBOUNDED or LIMIT line, not even a waived one (waived WAITS lines are allowed).
- One tile, both threads allowed, thread 0 started by the host. At most 256 words if it fits (then it runs on any tile), up to
  512 allowed (tile 0 only).

## What the judge does

It runs the firmware at 60, 50 and 24 MHz, 15 to 35 ms a run, for several addresses and station bit times, with the packets
above, random ones with N from 0 to 15 both ways, and every case named on this sheet. It decodes the pins itself and with
sigrok, compares the packets and the outbox, and measures every limit above. One run at 24 MHz lasts 7.4 ms with 8 bytes in
the inbox before the start; there the host needs up to 2000 cycles to fetch an outbox byte; otherwise it reads at once.
