# pjon: a frame shorter than its LENGTH is shown as a valid relation, with no warning

Draft for Ahan to post himself (F-011 d). Reproduced on libsigrokdecode
master `71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53),
with sigrok-cli 0.7.2. `decoders/pjon/pd.py` last changed upstream on
2020-07-17 (`c32de941d4`, GitHub API, fetched 2026-12-18), so the pinned
file is the current one.

## Summary

When the PJDL link layer ends a frame early (an idle or a new
FRAME_INIT before the number of bytes that the frame's LENGTH field
declares), `pjon` flushes the partial frame and emits its "Relations"
annotation (`RX 42 - TX 1`) as if the frame were complete. It emits no
warning: the missing payload bytes and the missing end CRC go unremarked,
and the end CRC is never checked. A truncated frame is therefore
indistinguishable, in the warnings row, from a good one.

## Reproduce

Two 1-bit VCD files (one signal `line`, PJDL mode 1 timing), in this folder:

- `pjon-whole.vcd`: one frame, `2a 02 08 40 01 61 01 a8` (RX_ID 42,
  TX info, LENGTH 8, meta CRC 40, TX_ID 1, payload `61 01`, end CRC `a8`).
- `pjon-truncated.vcd`: the same frame cut after its sixth byte, followed
  by idle.

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders
sigrok-cli -i pjon-whole.vcd -P pjdl:data=line:mode=1,pjon -A pjon
sigrok-cli -i pjon-truncated.vcd -P pjdl:data=line:mode=1,pjon -A pjon
```

Whole frame (correct):

```
pjon-1: RX_ID 42
pjon-1: CFG - - - - - - tx_info -
pjon-1: LENGTH 8 (PAYLOAD 2)
pjon-1: META_CRC 40
pjon-1: TX_ID 1
pjon-1: PAYLOAD 61 01
pjon-1: END_CRC a8
pjon-1: RX 42 - TX 1 - DATA 61 01
```

Truncated frame (6 of 8 bytes):

```
pjon-1: RX_ID 42
pjon-1: CFG - - - - - - tx_info -
pjon-1: LENGTH 8 (PAYLOAD 2)
pjon-1: META_CRC 40
pjon-1: TX_ID 1
pjon-1: RX 42 - TX 1
```

No annotation in the `warnings` row in either case.

## Expected

A warning on the truncated frame, for example "frame shorter than its
LENGTH (6 of 8 bytes)", and no relation, or a relation marked incomplete.

## Where

`frame_flush()` (called on IDLE, FRAME_DATA or the next FRAME_INIT) emits
the relation whenever any frame bytes were collected; it does not compare
`len(self.frame_bytes)` with the LENGTH field. The TODO above the IDLE
branch in `decode()` mentions warning on broken frames but only for
FRAME_DATA without FRAME_INIT.

## How we found it

Keyer's fault matrix (`docs/faults.md`, row `pjon`): one bit flipped in
flight on the bus split a 13-byte frame at the link layer; `pjon`
annotated the first part as a relation with no warning.

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18, so neither the tracker's address nor its rules come from a
fetched page. Ahan chooses.
