# jtag_ejtag: each DR scan is named and decoded under the next scan's instruction

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/jtag_ejtag/pd.py` last changed upstream
on 2020-01-10 (`923b450705`, GitHub API, fetched 2026-12-18).

## Summary

`jtag` sends, on the edge that enters Update-DR, `NEW STATE UPDATE-DR`
first and then the scan's `DR TDI` and `DR TDO`. `jtag_ejtag` names the
register (and, for CONTROL, splits the fields) in `handle_new_state()`,
from `self.last_data`, which at that moment still holds the previous DR
scan. So every DR scan is labelled at the next Update-DR, with the
instruction current then: the first scan after an IR change is decoded
as the new instruction's register, and the last scan of a capture is
never decoded.

## Reproduce

`jtag_ejtag-idcode-control.vcd` (TCK 1 MHz; `tck`, `tms`, `tdi`, `tdo`,
TDO held low): TAP reset; IR = 01h (IDCODE); a 32-bit DR scan of
12345678h; IR = 0Ah (CONTROL); a 32-bit DR scan of 00048000h (ProbEn,
bit 15, and PrAcc, bit 18, set).

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i jtag_ejtag-idcode-control.vcd -P jtag:tck=tck:tms=tms:tdi=tdi:tdo=tdo,jtag_ejtag --protocol-decoder-samplenum -A jtag_ejtag
sigrok-cli -i jtag_ejtag-idcode-control.vcd -P jtag:tck=tck:tms=tms:tdi=tdi:tdo=tdo --protocol-decoder-samplenum -A jtag=bitstrings-tdi
```

`jtag` finds the four scans (sample numbers are ns):

```
12500-17500 jtag-1: IR TDI: 00001 (0x1), 5 bits
22500-54500 jtag-1: DR TDI: 00010010001101000101011001111000 (0x12345678), 32 bits
60500-65500 jtag-1: IR TDI: 01010 (0xa), 5 bits
70500-102500 jtag-1: DR TDI: 00000000000001001000000000000000 (0x48000), 32 bits
```

`jtag_ejtag` (first lines):

```
12500-17500 jtag_ejtag-1: IDCODE: Select Device Identification (ID) register (0x01)
60500-65500 jtag_ejtag-1: CONTROL: Select EJTAG Control register (0x0A)
22500-54500 jtag_ejtag-1: CONTROL
53500-54500 jtag_ejtag-1: Acknowledge reset
42500-43500 jtag_ejtag-1: Assert peripheral reset
...
```

The IDCODE scan (22500-54500) is labelled CONTROL and its bits are read
as Control fields ("Assert peripheral reset" is bit 20 of 12345678h). The
CONTROL scan (70500-102500), with ProbEn and PrAcc set, gets no
annotation.

## Expected

22500-54500 labelled IDCODE (the register IR 01h selects), and
70500-102500 labelled CONTROL with its fields (ProbEn, PrAcc). A minimal
fix: do the work of `handle_new_state('UPDATE-DR')` when `DR TDO` (the
scan's last item) arrives, or keep the instruction of the scan in
progress with `last_data`.

## How we found it

Keyer's tier 2 `jtag_ejtag` judge writer read the decoder for its
predictions (FACTS_PROTOCOLS KT26.21: "`jtag_ejtag` names (and splits into
Control fields) the previous DR scan under the instruction current at
this Update-DR"). This capture confirms it on the pinned decoder.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
