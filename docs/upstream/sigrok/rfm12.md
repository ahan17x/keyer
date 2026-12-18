# rfm12: Frequency Setting and Synchron Pattern commands crash the decoder

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/rfm12/pd.py` last changed upstream on
2020-01-01 (`e144452bcd`, GitHub API, fetched 2026-12-18).

## Summary

Two of the RFM12's 16-bit commands stop the decoder:

- **Frequency Setting (Axxxh)**: `handle_frequency_setting_cmd()` reads
  `cmd[2]`, a third byte, from a two-byte command: `IndexError`. The
  12-bit F is `((cmd[0] & 0xF) << 8) + cmd[1]`.
- **Synchron Pattern (CExxh)**: `handle_synchron_pattern_cmd()` formats
  `pattern`, a name it never assigns: `NameError`. The pattern byte is
  `cmd[1]`.

Both are power-on defaults the datasheet lists (A680h, CED4h: HopeRF
RFM12B datasheet p. 14, FACTS_PROTOCOLS KT12.13), so a host that writes
its registers at start-up sends both.

## Reproduce

Three captures in this folder (SPI mode 0, 1 MHz; signals `cs`, `sck`,
`mosi`, `miso`), each one 16-bit command in one CS# frame:
`rfm12-config.vcd` (80D7h, Configuration Setting, decodes; for
comparison), `rfm12-frequency.vcd` (A680h), `rfm12-synchron.vcd` (CED4h).

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
for f in config frequency synchron; do
  sigrok-cli -i rfm12-$f.vcd -P spi:clk=sck:mosi=mosi:miso=miso:cs=cs,rfm12 -A rfm12
done
```

```
== config
rfm12-1: Frequency: 433MHz
rfm12-1: Changed
rfm12-1: Capacitance: 12.0pF
rfm12-1: Changed
== frequency
    f = ((cmd[1] & 0xF) << 8) + cmd[2]
IndexError: list index out of range
== synchron
    self.putx(0, 8, ['Pattern: %02X' % pattern])
NameError: name 'pattern' is not defined
```

## Expected

A680h decoded as a Frequency Setting with F = 680h; CED4h as a Synchron
Pattern command with pattern D4h (2DD4h, since the FIFO and Reset Mode
command's sp bit is 0 by default; datasheet p. 20, KT12.12).

## How we found it

Keyer's tier 2 `rfm12` judge writer read the decoder for its rules
(FACTS_PROTOCOLS KT12.18) and ran sigrok-cli on both commands; the
firmware brief then left them out. These captures confirm it on the
pinned decoder.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
