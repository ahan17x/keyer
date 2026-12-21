# jtag: a scan that passes through Pause-DR/IR gains one bit per pass

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/jtag/pd.py` last changed upstream on
2020-06-23 (`36d499e09a`, GitHub API, fetched 2026-12-18).

## Summary

`handle_rising_tck_edge()` appends the TDI/TDO bit on every rising TCK
edge whose old state is SHIFT-* or EXIT1-*, and at UPDATE-* drops one bit
(`bits_tdi[1:]` after the reverse: the bit sampled on the edge that leaves
Exit1, which is not shifted). That is right for Shift, ..., Exit1, Update.
A scan that leaves Exit1 for Pause (TMS low), and later returns through
Exit2 to Shift, also records the bit on the edge Exit1 -> Pause, and that
bit is never dropped: each pause adds one bit to the bitstring and the
count, and shifts the value.

## Reproduce

Two captures in this folder (TCK 1 MHz; signals `tck`, `tms`, `tdi`,
`tdo`). Both reset the TAP (five TCK with TMS high), go to Run-Test/Idle
and shift the 8-bit DR value A5h, LSB first.

- `jtag-dr8.vcd`: Shift-DR for 8 bits, the last with TMS high, then Update.
- `jtag-dr8-pause.vcd`: the same bits, but after the fourth bit
  Exit1-DR -> Pause-DR (two TCK) -> Exit2-DR -> Shift-DR, then the other
  four.

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i jtag-dr8.vcd -P jtag:tck=tck:tms=tms:tdi=tdi:tdo=tdo -A jtag=bitstrings-tdi
sigrok-cli -i jtag-dr8-pause.vcd -P jtag:tck=tck:tms=tms:tdi=tdi:tdo=tdo -A jtag=bitstrings-tdi
```

```
== dr8
jtag-1: DR TDI: 10100101 (0xa5), 8 bits
== dr8-pause
jtag-1: DR TDI: 101000101 (0x145), 9 bits
```

## Expected

Both `DR TDI: 10100101 (0xa5), 8 bits`: in Exit1, Pause and Exit2 the
register does not shift. (IEEE 1149.1 is not free; MIPS's M4K manual
MD00249 rev. 02.03, 8.4.2.7 to 8.4.2.9, restates the TAP states: Exit1-DR
is a state "in which all test data registers selected by the current
instruction retain their previous state"; Pause-DR lets the controller
"temporarily halt the shifting of data". FACTS_PROTOCOLS UP2.) A minimal
fix: collect on edges whose old state is SHIFT-* only, and on the edge
that leaves SHIFT-* for EXIT1-*, so no bit has to be dropped at UPDATE.

## How we found it

Keyer's tier 2 `jtag` judge writer read the decoder for the judge's
rules (FACTS_PROTOCOLS KT26.20: "a pass through Exit1, Pause adds a bit
to the scan"); the firmware brief then forbade Pause. This capture
confirms it on the pinned decoder.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
