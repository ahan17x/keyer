# atsha204a: the CRC is shown but never checked; an unknown opcode raises KeyError

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/atsha204a/pd.py` last changed upstream on
2020-01-01 (`e144452bcd`, GitHub API, fetched 2026-12-18).

Captures in this folder (signals `scl`, `sda`, 100 kHz), writes to 0x64
with word address 03h (command):

- `atsha204a-crc.vcd`: a DevRev command `07 30 00 00 00 03 5D` (CRC-16
  correct), then the same command with one CRC bit flipped,
  `07 30 00 00 00 02 5D`.
- `atsha204a-opcode.vcd`: a command with opcode 55h (not an ATSHA204A
  opcode) and a correct CRC.

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i atsha204a-crc.vcd -P i2c:scl=scl:sda=sda,atsha204a -A atsha204a
sigrok-cli -i atsha204a-opcode.vcd -P i2c:scl=scl:sda=sda,atsha204a -A atsha204a
```

## 1. A wrong CRC is not reported

Every block ends in a CRC-16 (polynomial 8005h, register 0, bytes fed
least significant bit first, low byte first; FACTS_PROTOCOLS KT31.1,
KT31.2; the device answers a bad CRC with status FFh, KT31.11).
`put_crc()` prints the two bytes and checks nothing, so the good and the
corrupted command decode the same apart from the printed bytes:

```
atsha204a-1: Word addr: COMMAND
atsha204a-1: Count: 7
atsha204a-1: Opcode: DevRev
atsha204a-1: Mode: 00
atsha204a-1: -
atsha204a-1: CRC: 03 5D
atsha204a-1: Word addr: COMMAND
atsha204a-1: Count: 7
atsha204a-1: Opcode: DevRev
atsha204a-1: Mode: 00
atsha204a-1: -
atsha204a-1: CRC: 02 5D
```

Expected: a warning on the second ("CRC error: expected 03 5D"), for
commands and responses alike. The decoder already has a warning
annotation class.

## 2. An unknown opcode: KeyError

```
    self.putx(s, [2, ['Opcode: %s' % OPCODES[s[2]]]])
KeyError: 85
```

Expected: "Opcode: unknown (55h)" and a warning, then decoding goes on.
`ZONES[...]` in `put_param1()` is indexed the same way.

## How we found it

Keyer's tier 2 `atsha204a` judge (`tools/judges/test_judge_atsha204a.py`):
the judge checks the CRC itself because the decoder does not, and uses
only the decoder's opcodes.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
