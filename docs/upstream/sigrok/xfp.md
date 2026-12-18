# xfp: any non-zero AUX alarm or warning threshold raises TypeError

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/xfp/pd.py` last changed upstream on
2020-01-01 (`7b37cec33a`, GitHub API, fetched 2026-12-18).

## Summary

`alarm_warnings()` decodes the 16-bit thresholds at lower-memory bytes
02h to 39h. Temperature, bias and power thresholds have their own
conversions; the AUX 1 and AUX 2 thresholds (bytes 2Ah to 39h) fall to
the `else` branch:

```python
self.annotate(name, "%d" % name, value, cnt_idx + idx,
        cnt_idx + idx + 1)
```

`name` is a string, so `"%d" % name` raises (the call also passes one
argument too many). A module that sets any AUX threshold therefore stops
the decoder at byte 39h, and nothing after it is decoded.

## Reproduce

Two captures in this folder (signals `scl`, `sda`, 100 kHz): a random read
at 0x50 of lower-memory bytes 00h to 39h, module identifier 06h (XFP),
temperature high alarm 4600h (70.0 C), other thresholds 0, except that in
`xfp-aux-set.vcd` the AUX 1 high alarm (bytes 2Ah, 2Bh) is 1234h.

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i xfp-aux-zero.vcd -P i2c:scl=scl:sda=sda,xfp -A xfp
sigrok-cli -i xfp-aux-set.vcd -P i2c:scl=scl:sda=sda,xfp -A xfp
```

The first prints

```
xfp-1: Module identifier: XFP
xfp-1: XFP
xfp-1: Temp high alarm: 70.0 C
xfp-1: 70.0 C
```

The second ends with

```
  File ".../xfp/pd.py", line 216, in alarm_warnings
    self.annotate(name, "%d" % name, value, cnt_idx + idx,
TypeError: format argument: %d requires a real number, not str
```

## Expected

`AUX 1 high alarm: 4660` (or the value in the unit that byte DEh selects
for AUX 1), and decoding continues.

Fix (minimal): `self.annotate(name, "%d" % value, cnt_idx + idx, cnt_idx + idx + 1)`.

## How we found it

Keyer's tier 2 `xfp` judge (`tools/judges/test_judge_xfp.py`): the judge
writer read the decoder and kept every AUX threshold at 0 for this reason.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
