# ltc242x: the legal "0-" code decodes as -3.000003 V

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/ltc242x/pd.py` last changed upstream on
2020-04-11 (`42233a5560`, GitHub API, fetched 2026-12-18).

## Summary

The LTC2421/LTC2422 output word is EOC, CH0/CH1, SIG, EXR and a 20-bit
code. At an input of zero the sign bit may read either way: Table 2 of the
data sheet lists "0+/0 –" with SIG "1/0" and all code bits 0, with the
note "The sign bit changes state during the 0 code" (FACTS_PROTOCOLS
UP8). So SIG = 0, EXR = 0, code = 0 is a valid result meaning 0 V.

`handle_input_voltage()` computes `-(2**21 - (data & 0x3FFFFF))`. That is
right for every other row of Table 2 (SIG = 1, or SIG = 0 with EXR = 1),
but for SIG = 0, EXR = 0 it gives -2^21, about twice the most negative
code. With the default 1.5 V reference it prints -3.000003 V.

## Reproduce

`ltc242x-zero.vcd` (in this folder; signals `cs`, `sck`, `mosi`, `miso`,
SPI mode 0) holds three CH0 results: 0+ (SIG 1, EXR 0, code 0), 0-
(SIG 0, EXR 0, code 0) and -1 LSB (SIG 0, EXR 1, code FFFFFh).

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i ltc242x-zero.vcd -P spi:clk=sck:mosi=mosi:miso=miso:cs=cs,ltc242x -A ltc242x
```

```
ltc242x-1: 0.000000V
ltc242x-1: -3.000003V
ltc242x-1: -0.000001V
```

## Expected

The second line should read 0.000000V (or -0.000000V). A minimal fix:
treat SIG = 0 with EXR = 0 as zero, or compute the value as
`code + EXR * 2**20` when SIG = 1 and `code - 2**20` when SIG = 0 with
EXR = 1.

## How we found it

Keyer's tier 2 `ltc242x` judge writer read the decoder for its rules and
noted that the judge must never send the 0- code; this capture confirms it
on the pinned decoder.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
