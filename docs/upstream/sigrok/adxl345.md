# adxl345: an axis value is built from a low byte of another axis or another transaction

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/adxl345/pd.py` last changed upstream on
2020-05-21 (`1bfb520c95`, GitHub API, fetched 2026-12-18).

## Summary

The data registers are DATAX0/DATAX1 (32h/33h), DATAY0/DATAY1 (34h/35h)
and DATAZ0/DATAZ1 (36h/37h), with "DATAx0 as the least significant byte
and DATAx1 as the most significant byte" (ADXL345 data sheet Rev. G,
Register 0x32 to Register 0x37; FACTS_PROTOCOLS UP7). The decoder keeps
one `self.data` for all three axes: `handle_reg_0x32/34/36` store the low
byte, and `get_axis_value()` for 33h/35h/37h combines whatever is stored
with the high byte. Nothing clears it at the end of a transaction or
checks which axis stored it. A read of a high byte after a low byte of
another axis, or of the same axis in an earlier transaction, prints a
16-bit value that is not in the device.

The data sheet only recommends a burst read of all six bytes ("to prevent
a change in data between reads of sequential registers"); single-byte
reads of these registers are valid.

## Reproduce

Two captures in this folder (SPI mode 3, 1 MHz; signals `cs`, `sck`,
`mosi`, `miso`):

- `adxl345-burst.vcd`: one multiple-byte read from 32h, data
  `34 12 78 56 BC 0A`. Decodes as X 1234h, Y 5678h, Z 0ABCh.
- `adxl345-x0-then-y1.vcd`: a single-byte read of DATAX0 (34h), then, in
  a second transaction, a single-byte read of DATAY1 (56h).

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i adxl345-burst.vcd -P spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol=1:cpha=1,adxl345 -A adxl345=reg-data
sigrok-cli -i adxl345-x0-then-y1.vcd -P spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol=1:cpha=1,adxl345 -A adxl345=reg-data
```

```
== burst
adxl345-1: 52
adxl345-1: X: 0x1234
adxl345-1: 120
adxl345-1: Y: 0x5678
adxl345-1: 188
adxl345-1: Z: 0x0ABC
== x0-then-y1
adxl345-1: 52
adxl345-1: Y: 0x5634
```

## Expected

For the second capture, `52` and then `86` (or a Y high byte of 56h): no
Y value, since DATAY0 was never read. A minimal fix: keep the stored low
byte per axis (or store the register it came from), and clear it when CS
rises (`reset` on the SPI `CS-CHANGE`).

## How we found it

Keyer's tier 2 `adxl345` judge writer read the decoder for its rules
("it carries a stale axis byte from one transaction into the next"); its
judge reads only the high byte from the combined text. These captures
confirm it on the pinned decoder.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
