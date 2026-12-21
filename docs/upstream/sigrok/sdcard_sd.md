# sdcard_sd: the CRC7 of a command is shown but never checked

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/sdcard_sd/pd.py` last changed upstream on
2020-01-13 (`9677dcf6c5`, GitHub API, fetched 2026-12-18).

## Summary

Every SD command and most responses end in a CRC7 (generator
x^7 + x^3 + 1 over the first 40 bits; FACTS_PROTOCOLS K29.3, KT7.3), and
CMD0 with argument 0 is `40 00 00 00 00 95` (KT7.4), CRC7 4Ah. The decoder
prints the CRC field (`CRC: 0x..`) and checks nothing, and it has no
warning annotation at all, so a command whose CRC is wrong decodes exactly
like a good one. A card ignores such a command; the decode does not say so.

## Reproduce

`sdcard_sd-cmd0-crc.vcd` in this folder (signals `clk`, `cmd`; 200 kHz):
CMD0 with its correct CRC7 (byte 95h), then CMD0 with one CRC bit flipped
(byte 97h, CRC7 4Bh).

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i sdcard_sd-cmd0-crc.vcd -P sdcard_sd:cmd=cmd:clk=clk -A sdcard_sd=fields:commands
```

```
sdcard_sd-1: Start bit
sdcard_sd-1: Transmission: host
sdcard_sd-1: Command: GO_IDLE_STATE (0)
sdcard_sd-1: Argument: 0x00000000
sdcard_sd-1: CRC: 0x4a
sdcard_sd-1: End bit
sdcard_sd-1: CMD0 (GO_IDLE_STATE): Reset all SD cards
sdcard_sd-1: Start bit
sdcard_sd-1: Transmission: host
sdcard_sd-1: Command: GO_IDLE_STATE (0)
sdcard_sd-1: Argument: 0x00000000
sdcard_sd-1: CRC: 0x4b
sdcard_sd-1: End bit
sdcard_sd-1: CMD0 (GO_IDLE_STATE): Reset all SD cards
```

## Expected

A warning on the second command (for example "CRC error: expected 0x4a"),
and the same check on responses that carry a CRC7 (R1, R6, R7, and R2's
internal CRC).

## How we found it

Keyer's fault matrix (`docs/faults.md`, row `sdcard_sd`): one bit flipped
in flight on CMD was predicted "caught" by the CRC7 and came out silent:
the corrupted command decoded with a different argument and no warning.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
