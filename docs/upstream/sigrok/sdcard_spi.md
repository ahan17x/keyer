# sdcard_spi: CMD55 followed by CMD0 (or any handled command but 41) raises AttributeError

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/sdcard_spi/pd.py` last changed upstream on
2020-01-10 (`927e2ba624`, GitHub API, fetched 2026-12-18).

## Summary

After CMD55 the decoder treats the next command as an ACMD. If that
command's index is one the decoder has a handler for (0, 1, 9, 16, 17, 24,
49, 55, 59) but is not 41, `decode()` looks up `handle_acmd<n>`, which
does not exist:

```python
handle_cmd = getattr(self, 'handle_%scmd%s' % (a, cmdstr))
```

A host that gives up after CMD55 and resets the card with CMD0, or that
sends CMD55 twice, stops the decoder for the rest of the capture.

## Reproduce

Two captures in this folder (SPI mode 0, 1 MHz; signals `cs`, `sck`,
`mosi`, `miso`), each one CS# frame: a command token, two FFh bytes on
MOSI, and R1 = 01h on MISO in the second of them, for each command.

- `sdcard_spi-acmd41.vcd`: CMD55 `77 00 00 00 00 65`, then ACMD41
  `69 40 00 00 00 77`. Decodes.
- `sdcard_spi-cmd55-cmd0.vcd`: CMD55, then CMD0 `40 00 00 00 00 95`.

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i sdcard_spi-acmd41.vcd -P spi:clk=sck:mosi=mosi:miso=miso:cs=cs,sdcard_spi -A sdcard_spi=commands-replies
sigrok-cli -i sdcard_spi-cmd55-cmd0.vcd -P spi:clk=sck:mosi=mosi:miso=miso:cs=cs,sdcard_spi -A sdcard_spi=commands-replies
```

```
== acmd41
sdcard_spi-1: CMD55 (APP_CMD): Next command is an application-specific command
sdcard_spi-1: R1: 0x01
sdcard_spi-1: ACMD41 (SD_SEND_OP_COND): Send HCS info and activate the card init process
sdcard_spi-1: R1: 0x01
== cmd55-cmd0
  File ".../sdcard_spi/pd.py", line 493, in decode
    handle_cmd = getattr(self, 'handle_%scmd%s' % (a, cmdstr))
AttributeError: 'Decoder' object has no attribute 'handle_acmd0'. Did you mean '.handle_cmd0' instead of '.handle_acmd0'?
```

## Expected

The command decoded (as ACMD0, unknown, through the generic path the
decoder already uses for indices it has no handler for, or as CMD0), and
decoding continues. A minimal fix: in `handle_command_token()`, send an
ACMD to the generic `HANDLE CMD999` path unless `handle_acmd<n>` exists.

## How we found it

Keyer's tier 1 `sdcard_spi` judge (`tools/judges/test_judge_sdcard_spi.py`,
FACTS_PROTOCOLS KT7.18): the judge writer read the decoder and the sheet
forbids any ACMD but 41.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
