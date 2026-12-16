# Protocol catalogue: the draw and the order of work

Written 2026-12-16 by the firmware session (branch `fw`, cut from
`keyer-s0`), on Ahan's instruction, before the beacon round below exists.
Decision D-081. Sections 1 to 4 do not change after the commit that adds
this file. Only section 5 (the round's value and the order) is filled in
afterwards.

**Notes added after the push.** Sections 1 to 4 keep their text; these
notes say what changed around them.

- 2026-12-16, about 17:05 UTC, renumbering (Ahan): the firmware session
  keeps its own records, so the two sessions never edit the same file.
  Decision D-081 above is **F-001** in `docs/FACTORY_LOG.md` (the hardware
  session's branch `s1` has its own D-081). Facts R1 to R3 keep their ids
  and moved to `docs/FACTS_PROTOCOLS.md`, where sources S90 and S91 are
  **SR1** and **SR2**. The run ids section 2 places in `WORKLOG.md` are in
  `docs/FACTORY_LOG.md`'s worklog.
- 2026-12-16, about 17:05 UTC, what a writer reads (Ahan): the blind
  writer's sandbox also holds `docs/SERIALIZER.md` and `docs/CAPTURE.md`,
  the chip's programmer guides, which are part of its manual.
  `docs/SEMANTICS.md` and `fw/` stay out. When this note was written,
  round 34880212 had not been published (it is due at 18:00 UTC) and no
  writer had started. The prediction in section 4 stays as pushed.

## 1. What this replaces, and why

`docs/heldout.md` section 2 ("The draw": Ahan rolls a die on camera, three
rolls per pool number) is **replaced** by this file. The dice draw was never
made: no roll was sent and no protocol in the pool has been touched, so no
result changes.

The reason is that a recorded die roll can be checked only by someone who
trusts the recording and the person rolling. A public randomness beacon
publishes its value from a third party, at a time fixed in advance, after
this file is public. Anyone can fetch the value, verify its signature, and
recompute the order with the five lines in section 3.

Everything else in `heldout.md` stands. The pool is its section 1.1: 45
decoders, numbered 1 to 45. Section 3 holds the rules for each drawn
protocol, and "the first five" there means the first five of the order
in section 5 below. Its results go in its section 4. The whole pool is
then worked through in the same order (the firmware session's brief).

## 2. The beacon and the round

The beacon is **drand**, the League of Entropy's mainnet, on its
**quicknet** chain (FACTS R1 to R3, sources S90 and S91):

| | |
|---|---|
| Chain hash | `52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971` |
| Scheme | `bls-unchained-g1-rfc9380` (unchained: a round's signature depends only on the round number and the group key) |
| Genesis time, period | 1692803367 (Unix seconds), 3 s |
| **Round** | **34880212** |
| Round start | genesis + (34880212 - 1) x 3 = 1797444000 = **2026-12-16 18:00:00 UTC** |

The commit that adds this file is pushed to the public repository
<https://github.com/ahan17x/keyer>, branch `fw`. GitHub records when the
push happened, through the workflow runs it starts (`check`, `docs`,
`sigrok`, `test` on branch `fw`; their ids are in `WORKLOG.md`). The push
was made about two and a half hours before the round, more than the one
hour the brief requires.

**Fetching and checking the value.**

```sh
curl -s https://api.drand.sh/52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971/public/34880212
curl -s https://drand.cloudflare.com/52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971/public/34880212
```

Both relays must return the same `randomness` and `signature`. The value
used below is the `randomness` field. It is SHA-256 of the signature
(FACTS R3), so check `sha256(bytes.fromhex(signature)).hexdigest() ==
randomness`. The signature is a BLS signature by the group key in the
chain's `/info` over SHA-256 of the round number as 8 big-endian bytes.
drand's client libraries check that signature for every value they fetch
(S90).

If the network has not produced the round at its time, the session waits.
On an unchained chain the round's signature, and so its value, is the same
whenever it is produced. Nothing is chosen until the value exists.

## 3. From the value to an order

`R` is the round's `randomness` field as 64 lowercase hexadecimal
characters. Each pool number `n` (1 to 45) gets the key
SHA-256 of the ASCII string `keyer-catalogue|R|n`, with `n` in decimal and
no padding. The order of work is the pool numbers sorted by their keys'
lowercase hexadecimal digests, smallest first. Equal keys would keep the
smaller pool number first; with SHA-256 that does not happen in practice.

```python
import hashlib
R = "..."   # the round's randomness, 64 lowercase hex characters
key = lambda n: hashlib.sha256(f"keyer-catalogue|{R}|{n}".encode("ascii")).hexdigest()
order = sorted(range(1, 46), key=key)   # sorted() is stable: a tie keeps the smaller n first
print(order)
```

Example with `R` = 64 zeros (not the draw): the order begins
`[7, 36, 32, 17, 19]`.

## 4. Prediction, made before the draw

A protocol **passes** when every rule of the brief holds: blind firmware,
the hidden test's sigrok decode matches, timing limits the decoder does not
check hold against the task sheet, a deliberately broken frame fails the
decoder, and it assembles at 60 MHz and 50 MHz with `--check-timing` at 0
faults. Program memory (256 words a core), pins and clock make a valid
fail ("does not fit").

**Prediction: 34 of the 45 pass on `keyer-s0`.**

Expected to fail or doubtful (11):
- `lfast`, `maple_bus`, `flexray`, `spdif`: rate. These need 3 to 15
  cycles a bit, and S/PDIF's cell rate is not a whole number of cycles at
  60 MHz.
- `cjtag`, `aud`: the decoder's state machine and the sources' detail
  are hard to fit in 256 words. AUD may have no public primary source.
- `usb_power_delivery`: BMC, 4b5b and CRC-32 in software in 256 words.
- `em4305`, `t55xx`: the reader-side gap encodings, and what the decoder
  accepts as a command.
- `sdcard_sd`: CRC-7 and CRC-16 on the command and data lines in 256 words.
- `swim`: open-drain timing at 2.75 us bits with the device's answer.

The other 34 are slow or clocked by Keyer. These are the single-wire
sensor and IR families, the Manchester and biphase codes, and the simple
clocked buses.

## 5. The round's value and the order

Fetched 2026-12-16 at 18:00:06 UTC, six seconds after the round's start,
from both relays with the commands of section 2. The two replies hold the
same round, signature and randomness. SHA-256 of the signature equals the
randomness (FACTS_PROTOCOLS R3).

| | |
|---|---|
| Round | 34880212 |
| Signature | `b3177cb08f123eb7346d8328d289b68943a8cfb186949757508f06ae0fdcc80a26ad801de9b2e58a8953fed31b88d9a2` |
| Randomness `R` | `8550825aa9a1238ee371ef9b22905e4d01cdf33454f62065d16e582e4a980b50` |

The order (section 3's five lines with this `R`):

```
[17, 12, 35, 41, 44, 21, 25, 39, 42, 40, 15, 27, 8, 4, 10, 36, 43, 7, 16, 37, 34, 2, 6, 14, 18, 9, 23, 31, 32, 5, 20, 3, 29, 13, 28, 26, 45, 24, 38, 11, 19, 30, 33, 22, 1]
```

| Order | Pool no. | Decoder | Name |
|---|---|---|---|
| 1 | 17 | `ir_rc6` | IR RC-6 |
| 2 | 12 | `flexray` | FlexRay |
| 3 | 35 | `sle44xx` | SLE44xx memory card |
| 4 | 41 | `tdm_audio` | Time division multiplex audio |
| 5 | 44 | `wiegand` | Wiegand interface |
| 6 | 21 | `mdio` | Management Data Input/Output |
| 7 | 25 | `onewire_link` | 1-Wire serial communication bus (link layer) |
| 8 | 39 | `swim` | STM8 SWIM bus |
| 9 | 42 | `tlc5620` | Texas Instruments TLC5620 |
| 10 | 40 | `t55xx` | RFID T55xx |
| 11 | 15 | `ir_nec` | IR NEC |
| 12 | 27 | `pjdl` | Padded Jittering Data Link |
| 13 | 8 | `dcf77` | DCF77 time protocol |
| 14 | 4 | `caliper` | Digital calipers |
| 15 | 10 | `em4100` | RFID EM4100 |
| 16 | 36 | `spdif` | Sony/Philips Digital Interface Format |
| 17 | 43 | `usb_power_delivery` | USB Power Delivery |
| 18 | 7 | `dali` | Digital Addressable Lighting Interface |
| 19 | 16 | `ir_rc5` | IR RC-5 |
| 20 | 37 | `st7735` | Sitronix ST7735 |
| 21 | 34 | `seven_segment` | 7-segment display |
| 22 | 2 | `aud` | Advanced User Debugger |
| 23 | 6 | `cjtag` | Compact Joint Test Action Group (IEEE 1149.7) |
| 24 | 14 | `i2s` | Integrated Interchip Sound |
| 25 | 18 | `ir_sirc` | Sony IR (SIRC) |
| 26 | 9 | `dsi` | Digital Serial Interface |
| 27 | 23 | `miller` | Miller encoding |
| 28 | 31 | `sda2506` | Siemens SDA 2506-5 |
| 29 | 32 | `sdcard_sd` | Secure Digital card (SD mode) |
| 30 | 5 | `cec` | HDMI-CEC |
| 31 | 20 | `maple_bus` | SEGA Maple bus |
| 32 | 3 | `avr_pdi` | Atmel Program and Debug Interface |
| 33 | 29 | `rc_encode` | Remote control encoder |
| 34 | 13 | `graycode` | Gray code and rotary encoder |
| 35 | 28 | `qi` | Qi charger protocol |
| 36 | 26 | `ook` | On-off keying |
| 37 | 45 | `xy2-100` | XY2-100(E) and XY-200(E) galvanometer protocol |
| 38 | 24 | `morse` | Morse code |
| 39 | 38 | `stepper_motor` | Stepper motor position / speed |
| 40 | 11 | `em4305` | RFID EM4205/EM4305 |
| 41 | 19 | `lfast` | NXP LFAST interface |
| 42 | 30 | `sae_j1850_vpw` | SAE J1850 VPW. |
| 43 | 33 | `sdq` | Texas Instruments SDQ |
| 44 | 22 | `microwire` | Microwire |
| 45 | 1 | `am230x` | Aosong AM230x/DHTxx/RHTxx |

**The first five** (heldout.md section 3's fuller rules): `ir_rc6`, `flexray`,
`sle44xx`, `tdm_audio`, `wiegand`. One of the eleven protocols that section 4 doubted is among them:
`flexray` (rate). Two more come early: `swim` at 8 and `t55xx` at 10.
