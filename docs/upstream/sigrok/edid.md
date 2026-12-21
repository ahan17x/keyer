# edid: green and white chromaticity lose their two low bits; a 256-byte read crashes the decoder

Draft for Ahan to post himself (F-011 d). Two defects in `decoders/edid/pd.py`,
reproduced on libsigrokdecode master `71f451443029322d57376214c330b518efd84f88`
(2024-10-01, FACTS M53) with sigrok-cli 0.7.2. The file last changed
upstream on 2020-01-10 (`393ea849a1`, GitHub API, fetched 2026-12-18), so
the pinned file is the current one. They could go in as two reports.

Captures in this folder (signals `scl`, `sda`, 100 kHz, 1 ns timescale):

- `edid-block0.vcd`: a random read at 0x50 (write offset 0, repeated
  START, read 128 bytes). A valid EDID 1.3 block with checksum OK, the
  sRGB bit set and the chromaticity bytes 19h to 22h
  `EE 91 A3 54 4C 99 26 0F 50 54`.
- `edid-256.vcd`: the same block with byte 7Eh = 1 (one extension) and its
  checksum adjusted, read in one 256-byte transfer together with a
  128-byte CEA extension block (tag 02h).

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i edid-block0.vcd -P i2c:scl=scl:sda=sda,edid -A edid
sigrok-cli -i edid-256.vcd -P i2c:scl=scl:sda=sda,edid -A edid
```

## 1. Green and white chromaticity drop bits 1:0 of their 10-bit values

`decode_chromaticity()` builds each 10-bit coordinate from a high byte
and two low bits packed into byte 19h (red, green) or 1Ah (blue, white).
Red and blue shift their masks correctly; green and white shift theirs too
far, so the low bits are always 0:

```python
greenx = (self.cache[offset+4] << 2) + ((self.cache[offset] & 0x0c) >> 6)    # always + 0
greeny = (self.cache[offset+5] << 2) + ((self.cache[offset] & 0x03) >> 4)    # always + 0
whitex = (self.cache[offset+8] << 2) + ((self.cache[offset+1] & 0x0c) >> 6)  # always + 0
whitey = (self.cache[offset+9] << 2) + ((self.cache[offset+1] & 0x03) >> 4)  # always + 0
```

With the bytes above, the decoder prints

```
edid-1: Chromacity green: X 0.297, Y 0.598
edid-1: Chromacity white: X 0.312, Y 0.328
```

and with the shifts `>> 2` and `>> 0` the values are green X 0.300
(307/1024), Y 0.600 (614/1024), white X 0.312 (320/1024), Y 0.329
(337/1024). Red and blue print correctly (0.640, 0.330; 0.150, 0.060).

Fix: `>> 2` for the `0x0c` masks and no shift for the `0x03` masks.

## 2. Reading past byte 127 in one transfer raises IndexError

A host may read the base block and its extension in one sequential read
from offset 0. After the 128th byte the decoder sets `St.EXTENSIONS`
with `self.extension` still 0, so the 129th byte takes
`cache = self.ext_cache[-1]` (an empty list, since the bytes went to
`self.cache`) and `v = cache[self.cnt - 1]` with `cnt` 129:

```
srd: IndexError: Calling edid-1 decode() failed: list index out of range
srd: Traceback (most recent call last):
  File ".../edid/pd.py", line 235, in decode
    v = cache[self.cnt - 1]
IndexError: list index out of range
```

Every annotation of the base block before it is still printed; nothing
after it is decoded. sigrok-cli exits 0.

Expected: the extension block decoded (or, at least, no exception): for
example treat the bytes after the base block as extension 1 when byte
7Eh is non-zero, as an explicit offset write of 128 does.

## How we found it

Keyer's tier 2 `edid` judge (`tools/judges/test_judge_edid.py`): the judge
writer read the decoder to set what the judge expects; the judge keeps
the decoder's printed values and the master NACKs byte 127.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
