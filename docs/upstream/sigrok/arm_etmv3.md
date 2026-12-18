# arm_etmv3: a one-byte branch keeps bit 6 of the old address, and Exception[8:4] is read from the wrong bits

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53)
with sigrok-cli 0.7.2. `decoders/arm_etmv3/pd.py` last changed upstream on
2024-10-01 (`03dc5f8505`, "Fix escape sequences ...", which the pinned
commit contains; GitHub API, fetched 2026-12-18).

Both are in `parse_branch_addr()` / `parse_exc_info()` with the default
`branch_enc=alternative`, Thumb state. Facts: ARM IHI 0014Q, ETMv3 signal
protocol (FACTS_PROTOCOLS UP12).

## 1. A one-byte branch packet keeps bit 6 of the previous address

A one-byte Thumb branch packet is `0 A[6:1] 1`, used when A[31:7] is
unchanged (IHI 0014Q, the alternative encoding figures). In the
alternative encoding the decoder always subtracts one from `addr_bits`
(the top bit marks exception information), also for a one-byte packet,
which has no such bit. So it fills from bit 6 instead of bit 7:
`addr |= ref_addr & (0xFFFFFFFF << addr_bits)` ORs in the old bit 6, and
a branch whose bit 6 goes from 1 to 0 is shown at the wrong address.

`etmv3-branch-1byte.vcd`: A-sync, I-sync at 0x080017dc, then the one-byte
branch `3d` to 0x080017bc. `etmv3-branch-2byte.vcd`: the same target in
two bytes, `bd 2f`.

```
== branch-1byte
arm_etmv3-1: I-Sync: Tracing enabled, PC 0x080017dc, thumb state
arm_etmv3-1: Branch to 0x080017fc
== branch-2byte
arm_etmv3-1: I-Sync: Tracing enabled, PC 0x080017dc, thumb state
arm_etmv3-1: Branch to 0x080017bc
```

Expected: `Branch to 0x080017bc` both times. A minimal fix: subtract the
exception bit only when `addrlen >= 2`.

## 2. Exception[8:4] comes from the wrong bits of information byte 1

Exception information byte 1 is `C 0 Hyp Exception[8:4]`: Exception[8:4]
in bits 4:0, Hyp in bit 5 (IHI 0014Q, the exception information byte
figures; byte 1 is sent only for exception numbers above 15). The decoder
computes `exc = ((excv >> 1) & 0x0F) | ((excv >> 7) & 0x1F0)`, which takes
bits 6:4 of byte 1 as Exception[8:6] and drops bits 3:0 (Hyp, read from
bit 5 by the same function, is right). So exception 0x018 (IRQ8 on
ARMv7-M, Table 7-11) is shown as 0x008, IRQ0.

`etmv3-exc-08.vcd` and `etmv3-exc-18.vcd`: a branch to 0x080017c0 with
exception 0x08 (one information byte, `10`) and 0x18 (two, `90 01`).

```
== exc-08
arm_etmv3-1: Branch to 0x080017c0, exception IRQ0
== exc-18
arm_etmv3-1: Branch to 0x080017c0, exception IRQ0
```

Expected: `exception IRQ8` for the second. A minimal fix:
`((excv >> 3) & 0x1F0)`.

## Reproduce

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
for f in branch-1byte branch-2byte exc-08 exc-18; do
  sigrok-cli -i etmv3-$f.vcd -P uart:rx=swo:baudrate=115200,arm_etmv3 -A arm_etmv3 | grep -E "Sync|Branch"
done
```

The captures are an SWO line in UART mode (115200 8N1, signal `swo`): the
ETMv3 bytes A-sync `00 00 00 00 00 80`, I-sync `08 21 dd 17 00 08`, then
the branch.

## Also seen, not drafted

The decoder's exception name table differs from Table 7-11 from 0x012 up;
Keyer's judge reads the names from the pinned file and sends only 1 to 15.

## How we found it

Keyer's tier 2 `arm_etmv3` judge writer confirmed both with sigrok-cli
0.7.2; its task sheet asks for two address bytes when bit 6 falls and for
exceptions 1 to 15 only. These captures reproduce both on the pinned
decoder.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
