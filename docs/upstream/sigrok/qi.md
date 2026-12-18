# qi: "Checksum error" is emitted in the "Packet checksum OK" annotation class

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

## How we found it

Keyer's fault matrix (`docs/faults.md`, row `qi`), while reading how the
decoder reports a damaged packet.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
