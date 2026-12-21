# qi: even-length packets vanish; PCH and XID raise; "Checksum error" is emitted in the "Packet checksum OK" class

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/qi/pd.py` last changed upstream on
2020-01-01 (`e144452bcd`, GitHub API, fetched 2026-12-18).

## Summary

The decoder declares two classes, `packet-checksum-ok` (6) and
`packet-checksum-err` (7), but `process_packet()` emits both outcomes in
class 6:

```python
self.put(self.bytesi[-1], self.samplenum, self.out_ann,
         [6, ['Checksum OK', 'OK']] if \
         calc_checksum(self.packet) == self.packet[-1]
         else [6, ['Checksum error', 'ERR']])
```

Class 7 is never used. Anything that selects checksum errors by class (an
`-A qi=packet-checksum-err` filter, or a tool reading the class id) misses
every one of them, and a filter for good packets shows the bad ones as
well.

## Reproduce

`qi-checksum.vcd` in this folder (signal `qi`, 1 us steps, 2 kHz
bi-phase): two Control Error packets, `03 00 03` (checksum correct), then
`03 00 02` (checksum wrong).

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i qi-checksum.vcd -P qi:qi=qi -A qi=packets
sigrok-cli -i qi-checksum.vcd -P qi:qi=qi -A qi=packet-checksum-err
sigrok-cli -i qi-checksum.vcd -P qi:qi=qi -A qi=packet-checksum-ok
```

```
== -A qi=packets
qi-1: Control Error: 0
qi-1: Checksum OK
qi-1: Control Error: 0
qi-1: Checksum error
== -A qi=packet-checksum-err
== -A qi=packet-checksum-ok
qi-1: Checksum OK
qi-1: Checksum error
```

## Expected

`Checksum error` in class 7, so the second filter prints it and the third
does not. Fix: `else [7, ['Checksum error', 'ERR']]`.

## Also: every packet with an even number of bytes vanishes

A packet ends at the edge in the centre of its final stop bit; only after
an odd number of bytes does switching the modulator off add one more edge
(Qi v2.2.1 Communications Physical Layer 2.4.5, Figure 6;
FACTS_PROTOCOLS K35.8). The decoder reads a bit when the edge that ends
it arrives (`handle_transition`), so after an even number of bytes the
second half of the last stop bit never ends: the checksum byte is never
read and `process_packet()` never runs. Nothing is shown for the packet;
the next preamble clears the buffer and the next packet decodes alone.
Every header whose message size (Table 9) is even gives an even length:
20h-2Fh, 40h-4Fh, 60h-6Fh, 80h-87h, 90h-97h, A0h-A7h, B0h-B7h, C0h-C7h,
D0h-D7h, E0h-E3h, E8h-EBh, F0h-F3h, F8h-FBh. Specific Request (20h) and
Extended Identification (81h) are among them (Communications Protocol, the table of packet types;
FACTS_PROTOCOLS UP6).

- `qi-srq-then-ce.vcd`: Specific Request `20 00 00 20`, then Control
  Error `03 00 03`.
- `qi-xid-then-ce.vcd`: Extended Identification `81 01 02 03 04 05 06 07
  08 89`, then Control Error `03 00 03`.

```sh
sigrok-cli -i qi-srq-then-ce.vcd -P qi:qi=qi -A qi=packets
sigrok-cli -i qi-srq-then-ce.vcd -P qi:qi=qi -A qi=bytes
```

```
== -A qi=packets
qi-1: Control Error: 0
qi-1: Checksum OK
== -A qi=bytes (start, parity and stop bits left out)
qi-1: 20
qi-1: 00
qi-1: 00
qi-1: 03
qi-1: 00
qi-1: 03
```

The SRQ's checksum byte (20h) is missing and the SRQ is never shown; the
XID capture is the same (its checksum 89h is missing). Expected: both
packets decoded. A fix: when no edge follows the centre of a stop bit
within, say, 1.25 bit times, take the bit as a ONE and finish the byte.

## Also: Power Control Hold-off (06h) and Extended Identification (81h) raise

Both are packets of the Qi Communications Protocol (06h PCH, 1-byte
message; 81h XID, 8 bytes; UP6). In `process_packet()`:

- 06h: `self.putp([...], 'PCH')` passes a second argument to `putp`,
  which takes one: `TypeError: Decoder.putp() takes 2 positional
  arguments but 3 were given`.
- 81h: `'%02x...' % self.packet[1:-1]` formats a list, not a tuple
  (`TypeError: %x format: an integer is required, not list`), but because the
  XID packet is 10 bytes long the even-length loss above hides it.

`qi-pch.vcd`: one PCH packet `06 05 03` (5 ms):

```
sigrok-cli -i qi-pch.vcd -P qi:qi=qi -A qi=packets
srd: TypeError: Protocol decoder instance qi-1: : Decoder.putp() takes 2 positional arguments but 3 were given
```

Expected: `Power Control Hold-off: 5ms`. Fixes: drop the `'PCH'`
argument; `tuple(self.packet[1:-1])`.

## How we found it

Keyer's fault matrix (`docs/faults.md`, row `qi`), while reading how the
decoder reports a damaged packet (the class). Keyer's tier 1 `qi` judge
writer (FACTS_PROTOCOLS K35.14, K35.16) for the other two; its judge
sends only odd-length packets and leaves 06h out.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
