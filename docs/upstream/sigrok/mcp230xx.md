# mcp230xx: with IOCON.BANK = 1 the MCP23017's IODIRB is mapped to 0Bh instead of 10h

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/mcp230xx/pd.py` last changed upstream on
2024-10-01 (`165bc5b75c`, GitHub API, fetched 2026-12-18).

## Summary

The BANK = 1 register table is built as

```python
registers_mcp23017_bank1 = {(i + 5 if i > 11 else i): ... for i in range(22)}
```

Index 11 (IODIRB, the first port B register) keeps address 11 (0Bh)
instead of moving to 10h. The MCP23017 data sheet (DS20001952C, Table 3-4,
"CONTROL REGISTER SUMMARY (IOCON.BANK = 1)") puts port A at 00h to 0Ah and
port B at 10h to 1Ah, IODIRB at 10h (FACTS_PROTOCOLS UP1). So with BANK = 1
a write to IODIRB is reported as an inaccessible register, and a write to
the unimplemented 0Bh is reported as IODIRB. The other port B registers
(11h to 1Ah) are right.

## Reproduce

`mcp23017-bank1.vcd` in this folder (signals `scl`, `sda`, 100 kHz): three
writes to 0x20: IOCON (0Ah in BANK = 0) = 80h, setting BANK = 1; then 10h
= 00h (IODIRB in BANK = 1); then 0Bh = 55h (unimplemented in BANK = 1).

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i mcp23017-bank1.vcd -P i2c:scl=scl:sda=sda,mcp230xx:type=MCP23017 -A mcp230xx
```

```
mcp230xx-1: Write IOCON: 80
mcp230xx-1: Error: Register 16 not accessible
mcp230xx-1: Write IODIRB: 55
```

## Expected

```
mcp230xx-1: Write IOCON: 80
mcp230xx-1: Write IODIRB: 00
mcp230xx-1: Error: Register 11 not accessible
```

Fix: `(i + 5 if i > 10 else i)`.

## How we found it

Keyer's tier 2 `mcp230xx` judge (`tools/judges/test_judge_mcp230xx.py`):
the judge writer compared the decoder's tables with the data sheet and
never sets BANK = 1 for this reason.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
