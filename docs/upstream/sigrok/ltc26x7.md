# ltc26x7: an I2C general call (or any address 00h to 0Fh) hangs the decoder; a reserved command raises

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/ltc26x7/pd.py` last changed upstream on
2020-04-11 (`629f90af26`, GitHub API, fetched 2026-12-18).

## Summary

`ltc26x7` decodes the address of every I2C write on the bus.
`handle_slave_addr()` packs address bits 6, 5, 4, 1, 0 into a 5-bit
number and subtracts 4, then `convert_ternary_str()` splits it into three
base-3 digits:

```python
while n:
    n, r = divmod(n, 3)
```

For a 7-bit address whose bits 6:4 are 0 (00h to 0Fh) the number is
negative, `divmod(-k, 3)` never reaches 0, and the loop runs forever
while its list grows. sigrok-cli never exits. Address 00h is the general
call, which addresses every device on the bus (UM10204 rev. 7.0, 3.1.13;
FACTS_PROTOCOLS UP3), so one general call from another master or a
software reset on a shared bus stops the decode for good.

## Reproduce

Two captures in this folder (I2C 100 kHz; signals `scl`, `sda`):

- `ltc26x7-write.vcd`: one LTC2607 write to 10h (CA2..CA0 all GND):
  `30 80 00`, Write and Power Up DAC A, code 8000h.
- `ltc26x7-general-call.vcd`: a general call `S 00 06 P` first, then
  the same write.

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i ltc26x7-write.vcd -P i2c:scl=scl:sda=sda,ltc26x7 -A ltc26x7
sigrok-cli -i ltc26x7-general-call.vcd -P i2c:scl=scl:sda=sda,ltc26x7 -A ltc26x7
```

```
== write
ltc26x7-1: CA2=GND CA1=GND CA0=GND
ltc26x7-1: Write and Power Up DAC
ltc26x7-1: DAC A
ltc26x7-1: 0.750011V
== general-call
(no output; sigrok-cli had not exited after 20 s and was killed)
```

## Expected

The general call ignored, or shown as a warning, and the write after it
decoded as in the first capture. A minimal fix: in
`handle_slave_addr()`, return (or warn) when the packed address is below
4, i.e. when `(data & 0x70) == 0`, before `convert_ternary_str()`.

## Also: a reserved command raises KeyError, and the data bytes are read as commands

The datasheet calls the command and address codes it does not list
"reserved" ("should not be used"; LTC2607 rev. A, Table 2; FACTS_PROTOCOLS UP5), so this is
traffic a correct host never sends, but the decoder should say so
rather than fail. `handle_cmd_addr()` indexes `commands` and `addresses`
directly. `ltc26x7-reserved.vcd`: one write to 10h with command 0010b,
`20 80 00`:

```
ltc26x7-1: CA2=GND CA1=GND CA0=GND
srd: KeyError: Calling ltc26x7-1 decode() failed: 2
srd: KeyError: Calling ltc26x7-1 decode() failed: 8
ltc26x7-1: Write Input Register
ltc26x7-1: DAC A
```

The state never leaves "GET CMD ADDR", so the data bytes 80h and 00h
are taken as commands: 80h raises again and 00h is shown as a Write
Input Register command to DAC A. Expected: a warning for the reserved
code, and the two data bytes shown as data.

## How we found it

Keyer's tier 2 `ltc26x7` judge writer read the decoder (FACTS_PROTOCOLS
T49, once judged) and found that a firmware with a wrong address shift
would hang the decode, so its judge decodes `i2c` alone first. These
captures confirm it on the pinned decoder.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
