# ssi32: the decoder raises on a capture without MISO, and on a SIZE byte above msgsize - 4

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/ssi32/pd.py` last changed upstream on
2019-04-02 (`6cbba91f23`, GitHub API, fetched 2026-12-18).

Captures in this folder (SPI mode 0, 1 MHz, CS# low across one 64-byte
CTRL message; signals `cs`, `sck`, `mosi` and, where present, `miso`):

- `ssi32-ctrl.vcd`: a CTRL message with SIZE 8 on MOSI and a CTRL reply
  with SIZE 0 on MISO. Decodes correctly.
- `ssi32-mosi-only.vcd`: the same MOSI bytes, no MISO channel.
- `ssi32-size61.vcd`: a CTRL message whose SIZE byte is 61 (0x3D).

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i ssi32-ctrl.vcd -P spi:clk=sck:mosi=mosi:miso=miso:cs=cs,ssi32 -A ssi32
sigrok-cli -i ssi32-mosi-only.vcd -P spi:clk=sck:mosi=mosi:cs=cs,ssi32 -A ssi32
sigrok-cli -i ssi32-size61.vcd -P spi:clk=sck:mosi=mosi:miso=miso:cs=cs,ssi32 -A ssi32
```

The first prints

```
ssi32-1: > CTRL:0x29, LUN:0x5d, SIZE:0x08, CRC:0x98, DATA:0xe90ce983dad5ff0d
ssi32-1: < CTRL:0x29, LUN:0x5d, SIZE:0x00, CRC:0x98
```

## 1. No MISO: TypeError

`spi` passes `None` for MISO when the channel is not assigned.
`handle_ctrl()` compares `self.rx_size = self.miso_bytes[2]` with 0:

```
  File ".../ssi32/pd.py", line 84, in handle_ctrl
    if self.rx_size > 0:
TypeError: '>' not supported between instances of 'NoneType' and 'int'
```

Nothing is shown for the TX direction either, though MOSI alone carries
it. Expected: the TX annotation, and the RX one skipped (or an error
saying that MISO is required).

## 2. SIZE above msgsize - 4: IndexError

With the default `msgsize` 64, a CTRL message has room for 60 data bytes.
The SIZE byte is taken from the wire without a bound, and
`self.es_array[self.tx_size + 3]` reads past the message:

```
  File ".../ssi32/pd.py", line 87, in handle_ctrl
    self.es_cmd = self.es_array[self.tx_size + 3]
IndexError: list index out of range
```

The same holds for a reply's SIZE on MISO (`self.es_array[self.rx_size + 3]`).
A single corrupted SIZE byte stops the decoder for the rest of the capture.
Expected: an annotation that the SIZE does not fit the message, and the
decoder continuing.

## How we found it

Keyer's tier 2 `ssi32` judge (`tools/judges/test_judge_ssi32.py`): the judge
writer read the decoder and wired MISO in every judge run for this reason.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
