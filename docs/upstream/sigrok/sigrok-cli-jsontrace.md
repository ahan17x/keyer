# sigrok-cli: --protocol-decoder-jsontrace writes annotation text into JSON strings unescaped

Draft for Ahan to post himself (F-011 d; FACTORY_LOG FB-010, FB-016).
Reproduced with sigrok-cli 0.7.2 (Homebrew) and the decoders of
libsigrokdecode master `71f451443029322d57376214c330b518efd84f88` (FACTS M53).
The code is the same on sigrok-cli master: `jsontrace_annotation()` in
`decode.c` at the GitHub mirror's master (newest commit `f44dd91347`, 2024-08-26;
fetched 2026-12-18) still prints

```c
printf("\"%s\": \"%s\"", "name", pda->ann_text[0]);
```

(and `row_text` the same way), so a double quote, a backslash or a
newline in a decoder's text ends up raw inside a JSON string. The file's
own comment ("BEWARE of the unfortunate JSON format limitation ...")
notes the formatting is done by hand.

## Reproduce

Two captures in this folder:

- `nrf24l01-r-status.vcd` (SPI mode 0, 1 MHz; `cs`, `sck`, `mosi`, `miso`):
  one R_REGISTER STATUS. `nrf24l01` quotes register names and values.
- `mxc6225xu-read.vcd` (I2C 100 kHz; `scl`, `sda`): a read of
  registers 00h to 02h at 0x15. `mxc6225xu`'s STATUS text has several
  lines.

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i nrf24l01-r-status.vcd -P spi:clk=sck:mosi=mosi:miso=miso:cs=cs,nrf24l01 -A nrf24l01 --protocol-decoder-jsontrace > a.json
sigrok-cli -i mxc6225xu-read.vcd -P i2c:scl=scl:sda=sda,mxc6225xu -A mxc6225xu --protocol-decoder-jsontrace > b.json
python3 -c 'import json; json.load(open("a.json"))'
python3 -c 'import json; json.load(open("b.json"))'
```

`a.json` holds

```
{"ph": "B", "ts": 3.500000, "pid": "nrf24l01-1", "tid": "Commands", "name": "Cmd R_REGISTER "STATUS""},
```

and Python's `json` stops with `Expecting ',' delimiter: line 2 column 94`.
`b.json` holds the STATUS text with raw line breaks inside the string;
`json` stops with `Invalid control character at: line 6 column 135`.

## Expected

Valid JSON: `\"`, `\\` and `\n` (and the other control characters as
`\u00XX`) inside the strings.

## How we found it

Keyer's judges read decoder output through the JSON trace
(`tools/proto_judge.py`); the `nrf24l01` (FB-010) and `mxc6225xu` (FB-016)
judge writers found that the trace did not parse, and `proto_judge.decode`
now repairs both cases.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
