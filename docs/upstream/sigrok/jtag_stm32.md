# jtag_stm32: ABORT is decoded from TDO, from the wrong bit, and always warns

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/jtag_stm32/pd.py` last changed upstream
on 2019-04-02 (`6cbba91f23`, GitHub API, fetched 2026-12-18).

## Summary

The JTAG-DP ABORT register is written by the debugger: a 35-bit scan
from TDI whose bits 34:3 are ABORT[31:0], so DAPABORT is scan bit 3, and
the value to scan is 0x000000008 (Arm IHI 0031C, ADIv5, 3.4.4 and Figure
3-8; FACTS_PROTOCOLS UP4). In `jtag_stm32`:

- `decode()` treats ABORT like IDCODE and waits for `DR TDO`, so it
  decodes what the target shifts out, not the write.
- `handle_reg_abort()` drops the boundary-scan bypass bit and then takes
  DAPABORT from `bits[0]`, the most significant bit (scan bit 34), not
  bit 3.
- It warns unless `bits[:-1]` equals 31 zeros, but the string is 34
  characters long, so the warning fires on every ABORT scan.

## Reproduce

Two captures in this folder (TCK 1 MHz; signals `tck`, `tms`, `tdi`,
`tdo`, TDO held low). Both reset the TAP and do one 9-bit IR scan (the
Cortex-M3 TAP's 4 bits first, then 11111, BYPASS, for the boundary-scan
TAP) and one DR scan.

- `jtag_stm32-bypass.vcd`: IR BYPASS, DR 2 bits. For comparison.
- `jtag_stm32-abort.vcd`: IR ABORT (1000), DR 36 bits: the 35-bit ABORT
  chain with 0x000000008 (DAPABORT = 1), then the boundary-scan bypass bit.

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i jtag_stm32-abort.vcd -P jtag:tck=tck:tms=tms:tdi=tdi:tdo=tdo,jtag_stm32 -A jtag_stm32
sigrok-cli -i jtag_stm32-abort.vcd -P jtag:tck=tck:tms=tms:tdi=tdi:tdo=tdo -A jtag=bitstrings-tdi
```

```
jtag_stm32-1: IR (BS TAP): BYPASS
jtag_stm32-1: IR (M3 TAP): ABORT
jtag_stm32-1: IR: ABORT
jtag_stm32-1: DAPABORT = 0: No DAP abort generated
jtag_stm32-1: WARNING: DAPABORT[31:1] reserved!

jtag-1: IR TDI: 111111000 (0x1f8), 9 bits
jtag-1: DR TDI: 000000000000000000000000000000001000 (0x8), 36 bits
```

## Expected

`DAPABORT = 1: DAP abort generated`, from TDI scan bit 3, with no
warning (ABORT[31:1] are 0). A minimal fix: handle ABORT on `DR TDI`
(like BYPASS), take ABORT[31:0] from scan bits 34:3 of the 35 M3-TAP
bits (dropping A[3:2] and RnW, scan bits 2:0), DAPABORT from scan bit 3,
and compare ABORT[31:1] with 31 zeros.

## How we found it

Keyer's tier 2 `jtag_stm32` judge writer read the decoder
(FACTS_PROTOCOLS KT48.D5) and left ABORT out of the task, since no
firmware could send it without a warning. These captures confirm it on
the pinned decoder.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
