# avr_isp: a vendor code other than 1Eh or 00h raises KeyError instead of the decoder's own warning

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/avr_isp/pd.py` last changed upstream on
2024-02-27 (`c600ee71ea`, GitHub API, fetched 2026-12-18).

## Summary

`handle_cmd_read_signature_byte_0x00()` looks the reply up in
`parts.vendor_code`, which has two entries (1Eh 'Atmel', 00h 'Device
locked'):

```python
v = vendor_code[self.vendor_code]
```

Any other value raises `KeyError` and stops the decoder, so the check a
few lines below, `Warning: Vendor code was not 0x1e (Atmel)!`, can only
ever fire for 00h. The commonest case is FFh: a target that does not
answer (not in programming mode, not connected) leaves MISO high.

## Reproduce

Two captures in this folder (SPI mode 0, 1 MHz; signals `cs` (the
target's RESET), `sck`, `mosi`, `miso`), each one Read Signature Byte 0
command, MOSI `30 00 00 00`:

- `avr_isp-sig-1e.vcd`: MISO `FF 30 00 1E`. Decodes.
- `avr_isp-sig-ff.vcd`: MISO `FF FF FF FF` (no answer).

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i avr_isp-sig-1e.vcd -P spi:clk=sck:mosi=mosi:miso=miso:cs=cs,avr_isp -A avr_isp
sigrok-cli -i avr_isp-sig-ff.vcd -P spi:clk=sck:mosi=mosi:miso=miso:cs=cs,avr_isp -A avr_isp
```

```
== 1e
avr_isp-1: Vendor code: 0x1e (Atmel)
== ff
    v = vendor_code[self.vendor_code]
KeyError: 255
```

(Any other byte, e.g. 1Fh with a well-formed echo `FF 30 00 1F`, gives
`KeyError: 31` the same way.)

## Expected

`Vendor code: 0xff (unknown)`, then the decoder's existing warnings
(`Unexpected bytes in reply!` for the FFh echo, `Vendor code was not
0x1e (Atmel)!`), and decoding continues. A minimal fix:
`v = vendor_code.get(self.vendor_code, 'unknown')`.

## How we found it

Keyer's tier 2 `avr_isp` judge writer read the decoder (FACTS_PROTOCOLS
KT29.17); the judge counts a decoder failure as a failure, so a firmware
that answered with the wrong byte would have stopped the decode rather
than failing on a warning. These captures confirm it on the pinned
decoder.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
