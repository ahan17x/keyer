# pca9571, tca6408a: cannot start with the newest released libsigrokdecode (0.5.3)

Draft for Ahan to post himself (F-011 d; FACTORY_LOG FB-015). Reproduced
with the decoders of libsigrokdecode master
`71f451443029322d57376214c330b518efd84f88` (2024-10-01, FACTS M53),
sigrok-cli 0.7.2 and libsigrokdecode 0.5.3 (Homebrew `0.5.3_2`). The
repository's tags (GitHub API, fetched 2026-12-18) show
`libsigrokdecode-0.5.3` as the newest release tag. Both decoders' `pd.py`
last changed upstream on 2021-02-13 (`114adb4997`, "Implement basic
flushing").

## Summary

`pca9571` and `tca6408a` register `srd.OUTPUT_LOGIC` in `start()` (a
logic output of the expander's pins). That constant is not in any
released libsigrokdecode, so with the released library every stack that
contains either decoder fails before decoding anything. They are the only
two decoders at that commit that use it.

## Reproduce

`pca9571-write.vcd` in this folder: one I2C write, address 0x25, data
0xA5 (signals `scl`, `sda`, 100 kHz).

```sh
export SIGROKDECODE_DIR=/path/to/libsigrokdecode/decoders   # at 71f4514
sigrok-cli -i pca9571-write.vcd -P i2c:scl=scl:sda=sda -A i2c          # decodes
sigrok-cli -i pca9571-write.vcd -P i2c:scl=scl:sda=sda,pca9571
sigrok-cli -i pca9571-write.vcd -P i2c:scl=scl:sda=sda,tca6408a
```

The last two print

```
AttributeError: module 'sigrokdecode' has no attribute 'OUTPUT_LOGIC'

Failed to start decode session.
```

(and sigrok-cli exits 0).

## Expected

Either the decoders start on the released library (register the logic
output only when `hasattr(srd, 'OUTPUT_LOGIC')`, keeping the
annotations), or a libsigrokdecode release that has `OUTPUT_LOGIC`.

## How we worked round it

`tools/proto_judge.py` runs these two from a directory whose
`__init__.py` supplies the constant as `OUTPUT_PYTHON`; the `pd.py`
files stay byte-identical to the pin (FB-015).

## Where to post

Not checked: `https://sigrok.org/bugzilla/` refused plain curl (403) on
2026-12-18. Ahan chooses.
