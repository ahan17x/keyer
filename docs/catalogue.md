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

## 6. Tier 2: the stacked decoders (written 2026-12-17, before its round)

Ahan's brief: after the pool, "the second tier, counted separately:
sigrok's stacked decoders (MIDI, DMX512, LIN, Modbus and the device
protocols over I2C, SPI and UART)". This section fixes that tier's pool,
draw, rules and prediction before its beacon round exists, the same way
sections 1 to 4 did for the pool (decision F-009 in `docs/FACTORY_LOG.md`).
Sections 1 to 5 are unchanged. Like them, this section does not change
after the commit that adds it, except section 6.6 (the round's value and
the order), filled in afterwards.

### 6.1 The pool: 60 decoders, numbered in alphabetical order of decoder id

The source is `heldout.md` section 1.3: the 63 stacked decoders at
libsigrokdecode `71f4514`. Three are left out by `heldout.md` rule 5
(nothing to implement): `i2cdemux` ("Demux I²C packets into per-slave-address
streams") and `i2cfilter` ("Filter out addresses/directions in an I²C
stream") only route another decoder's output, and `ook_vis` ("OOK
visualisation in various formats") only redraws `ook`'s, which is order 36
of the pool. The names are each decoder's own `longname`; the last column
is the decoder it stacks on.

| No. | Decoder | Name | Stacks on |
|---|---|---|---|
| 1 | `ad5626` | Analog Devices AD5626 | `spi` |
| 2 | `ad79x0` | Analog Devices AD79x0 | `spi` |
| 3 | `ade77xx` | Analog Devices ADE77xx | `spi` |
| 4 | `adf435x` | Analog Devices ADF4350/1 | `spi` |
| 5 | `adns5020` | Avago ADNS-5020 | `spi` |
| 6 | `adxl345` | Analog Devices ADXL345 | `spi` |
| 7 | `amulet_ascii` | Amulet LCD ASCII | `uart` |
| 8 | `arm_etmv3` | ARM Embedded Trace Macroblock v3 | `uart` |
| 9 | `arm_itm` | ARM Instrumentation Trace Macroblock | `uart` |
| 10 | `arm_tpiu` | ARM Trace Port Interface Unit | `uart` |
| 11 | `atsha204a` | Microchip ATSHA204A | `i2c` |
| 12 | `avr_isp` | AVR In-System Programming | `spi` |
| 13 | `cc1101` | Texas Instruments CC1101 | `spi` |
| 14 | `cfp` | 100 Gigabit C form-factor pluggable | `mdio` |
| 15 | `dmx512` | Digital MultipleX 512 | `uart` |
| 16 | `ds1307` | Dallas DS1307 | `i2c` |
| 17 | `ds2408` | Maxim DS2408 | `onewire_network` |
| 18 | `ds243x` | Maxim DS2432/3 | `onewire_network` |
| 19 | `ds28ea00` | Maxim DS28EA00 1-Wire digital thermometer | `onewire_network` |
| 20 | `edid` | Extended Display Identification Data | `i2c` |
| 21 | `eeprom24xx` | 24xx I²C EEPROM | `i2c` |
| 22 | `eeprom93xx` | 93xx Microwire EEPROM | `microwire` |
| 23 | `enc28j60` | Microchip ENC28J60 | `spi` |
| 24 | `hdcp` | HDCP over HDMI | `i2c` |
| 25 | `jtag_ejtag` | Joint Test Action Group / EJTAG (MIPS) | `jtag` |
| 26 | `jtag_stm32` | Joint Test Action Group / ST STM32 | `jtag` |
| 27 | `lin` | Local Interconnect Network | `uart` |
| 28 | `lm75` | National LM75 | `i2c` |
| 29 | `ltc242x` | Linear Technology LTC242x | `spi` |
| 30 | `ltc26x7` | Linear Technology LTC26x7 | `i2c` |
| 31 | `max72xx` | Maxim MAX7219/MAX7221 | `spi` |
| 32 | `mcp230xx` | Microchip MCP230XX | `i2c` |
| 33 | `midi` | Musical Instrument Digital Interface | `uart` |
| 34 | `mlx90614` | Melexis MLX90614 | `i2c` |
| 35 | `modbus` | Modbus RTU over RS232/RS485 | `uart` |
| 36 | `mrf24j40` | Microchip MRF24J40 | `spi` |
| 37 | `mxc6225xu` | MEMSIC MXC6225XU | `i2c` |
| 38 | `nes_gamepad` | Nintendo Entertainment System gamepad | `spi` |
| 39 | `nrf24l01` | Nordic Semiconductor nRF24L01(+) | `spi` |
| 40 | `nrf905` | Nordic Semiconductor nRF905 | `spi` |
| 41 | `nunchuk` | Nintendo Wii Nunchuk | `i2c` |
| 42 | `onewire_network` | 1-Wire serial communication bus (network layer) | `onewire_link` |
| 43 | `ook_oregon` | Oregon Scientific | `ook` |
| 44 | `pan1321` | Panasonic PAN1321 | `uart` |
| 45 | `pca9571` | NXP PCA9571 | `i2c` |
| 46 | `pjon` | PJON | `pjon_link` |
| 47 | `rfm12` | HopeRF RFM12 | `spi` |
| 48 | `rgb_led_spi` | RGB LED string decoder (SPI) | `spi` |
| 49 | `rtc8564` | Epson RTC-8564 JE/NB | `i2c` |
| 50 | `sbus_futaba` | Futaba SBUS (Serial bus) | `uart` |
| 51 | `sdcard_spi` | Secure Digital card (SPI mode) | `spi` |
| 52 | `sipi` | NXP SIPI interface | `lfast` |
| 53 | `spiflash` | SPI flash/EEPROM chips | `spi` |
| 54 | `ssi32` | Synchronous Serial Interface (32bit) | `spi` |
| 55 | `st25r39xx_spi` | STMicroelectronics ST25R39xx | `spi` |
| 56 | `tca6408a` | Texas Instruments TCA6408A | `i2c` |
| 57 | `usb_packet` | Universal Serial Bus (LS/FS) packet | `usb_signalling` |
| 58 | `usb_request` | Universal Serial Bus (LS/FS) transaction/request | `usb_packet` |
| 59 | `x2444m` | Xicor X2444M/P | `spi` |
| 60 | `xfp` | 10 Gigabit Small Form Factor Pluggable Module (XFP) | `i2c` |

### 6.2 The beacon and the round

The same beacon and chain as section 2 (drand quicknet, chain hash
`52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971`,
genesis 1692803367, period 3 s), fetched and checked the same way, from
both relays.

| | |
|---|---|
| **Round** | **34894612** |
| Round start | genesis + (34894612 - 1) x 3 = 1797487200 = **2026-12-17 06:00:00 UTC** |

The commit that adds this section is pushed to branch `fw` at least one
hour before that time; the workflow runs it starts record when (their ids
go in `docs/FACTORY_LOG.md`'s worklog).

### 6.3 From the value to an order

As section 3, with its own prefix and range, so the two draws cannot
share keys:

```python
import hashlib
R = "..."   # round 34894612's randomness, 64 lowercase hex characters
key = lambda n: hashlib.sha256(f"keyer-tier2|{R}|{n}".encode("ascii")).hexdigest()
order = sorted(range(1, 61), key=key)   # stable: a tie keeps the smaller n first
print(order)
```

Example with `R` = 64 zeros (not the draw): the order begins
`[54, 31, 32, 23, 56]`.

### 6.4 The rules for each tier 2 protocol

Everything in the brief's rules for every protocol stands: a fresh blind
writer per protocol with only `isa.md`, `SERIALIZER.md`, `CAPTURE.md`, the
assembler, the simulator and a task sheet of fetched facts; a hidden judge
it never sees; 60 and 50 MHz with no LATE, UNBOUNDED or LIMIT line; a
deliberately broken frame must fail; up to three hand-ins; every result
recorded. What differs:

- **The decode.** The recorded pins go through the lower decoder and then
  the stacked one (for example `uart` then `midi`), and the stacked
  decoder's content must match, with no warning or error annotation from
  either layer.
- **Its own firmware.** The writer writes the lower layer too: it does not
  see `fw/` (the tier 1 firmware included), so a `midi` writer writes its
  own UART. A pass counts once, for the stacked decoder.
- **Where the content comes from.** The stacked decoders decode a device's
  commands, registers or frames. Keyer plays whichever side the judge
  writer shows the decoder judges best (usually the master issuing the
  device's commands, or the device answering a modelled master), with any
  checksum or CRC the protocol carries computed by the firmware.
- **Three-layer stacks** (`ds2408`, `ds243x`, `ds28ea00` on
  `onewire_network` on `onewire_link`; `usb_request` on `usb_packet` on
  `usb_signalling`) are decoded through all their layers.
- Failure reasons come from the same list as the pool's (memory, rate,
  crc, coding, pins, judge, other), tallied separately.

### 6.5 Prediction, made before the draw

**Prediction: 54 of the 60 pass on `keyer-s0`.** The pool's own
prediction was 34 of 45; all 44 judged when this section was written
passed, the eleven doubted ones included. This prediction is made with
that known.

Doubtful (6):
- `usb_packet`, `usb_request`: low-speed USB from blind firmware in 256
  words (NRZI, bit stuffing, CRC5 and CRC16, the host's or device's
  half of a transaction).
- `arm_etmv3`: the ETMv3 packet formats are the largest of any decoder
  here.
- `sdcard_spi`: CRC7 and the data block's CRC16 alongside the card's
  command state machine in 256 words.
- `pjon`: PJDL's timing with PJON's CRC8 and CRC32 in one core.
- `sipi`: SIPI's frames on top of LFAST at 5 Mbit/s (not yet read: its
  checks may need more than one core's 256 words).

The other 54 are command and register traffic over UART, I2C, SPI, 1-Wire,
JTAG, MDIO, Microwire and OOK, which the pool has shown Keyer's firmware
can carry.

### 6.6 The round's value and the order

Fetched 2026-12-17 at 06:01:56 UTC from both relays with section 2's
commands for round 34894612. The two replies hold the same round,
signature and randomness, and SHA-256 of the signature equals the
randomness (FACTS_PROTOCOLS R4, SR4).

| | |
|---|---|
| Round | 34894612 |
| Signature | `8b148810ef13ae0aef7c1b2697f662d92ba176586b7a6c5d6776da37d31315157212e98ebf47014eb9f578c83575721e` |
| Randomness `R` | `c354d1d863050fb4fccce027effb619b2dd19219618cc40a5560df9138e6b899` |

The order (section 6.3's lines with this `R`):

```
[38, 3, 19, 39, 36, 52, 51, 33, 43, 15, 31, 47, 42, 18, 41, 4, 55, 59, 13, 45, 28, 1, 50, 5, 35, 25, 24, 27, 12, 10, 11, 37, 23, 49, 60, 56, 57, 14, 46, 2, 32, 20, 40, 54, 9, 21, 48, 26, 30, 53, 58, 6, 29, 17, 44, 16, 8, 22, 34, 7]
```

| Order | No. | Decoder | Name | Stacks on |
|---|---|---|---|---|
| 1 | 38 | `nes_gamepad` | Nintendo Entertainment System gamepad | `spi` |
| 2 | 3 | `ade77xx` | Analog Devices ADE77xx | `spi` |
| 3 | 19 | `ds28ea00` | Maxim DS28EA00 1-Wire digital thermometer | `onewire_network` |
| 4 | 39 | `nrf24l01` | Nordic Semiconductor nRF24L01(+) | `spi` |
| 5 | 36 | `mrf24j40` | Microchip MRF24J40 | `spi` |
| 6 | 52 | `sipi` | NXP SIPI interface | `lfast` |
| 7 | 51 | `sdcard_spi` | Secure Digital card (SPI mode) | `spi` |
| 8 | 33 | `midi` | Musical Instrument Digital Interface | `uart` |
| 9 | 43 | `ook_oregon` | Oregon Scientific | `ook` |
| 10 | 15 | `dmx512` | Digital MultipleX 512 | `uart` |
| 11 | 31 | `max72xx` | Maxim MAX7219/MAX7221 | `spi` |
| 12 | 47 | `rfm12` | HopeRF RFM12 | `spi` |
| 13 | 42 | `onewire_network` | 1-Wire serial communication bus (network layer) | `onewire_link` |
| 14 | 18 | `ds243x` | Maxim DS2432/3 | `onewire_network` |
| 15 | 41 | `nunchuk` | Nintendo Wii Nunchuk | `i2c` |
| 16 | 4 | `adf435x` | Analog Devices ADF4350/1 | `spi` |
| 17 | 55 | `st25r39xx_spi` | STMicroelectronics ST25R39xx | `spi` |
| 18 | 59 | `x2444m` | Xicor X2444M/P | `spi` |
| 19 | 13 | `cc1101` | Texas Instruments CC1101 | `spi` |
| 20 | 45 | `pca9571` | NXP PCA9571 | `i2c` |
| 21 | 28 | `lm75` | National LM75 | `i2c` |
| 22 | 1 | `ad5626` | Analog Devices AD5626 | `spi` |
| 23 | 50 | `sbus_futaba` | Futaba SBUS (Serial bus) | `uart` |
| 24 | 5 | `adns5020` | Avago ADNS-5020 | `spi` |
| 25 | 35 | `modbus` | Modbus RTU over RS232/RS485 | `uart` |
| 26 | 25 | `jtag_ejtag` | Joint Test Action Group / EJTAG (MIPS) | `jtag` |
| 27 | 24 | `hdcp` | HDCP over HDMI | `i2c` |
| 28 | 27 | `lin` | Local Interconnect Network | `uart` |
| 29 | 12 | `avr_isp` | AVR In-System Programming | `spi` |
| 30 | 10 | `arm_tpiu` | ARM Trace Port Interface Unit | `uart` |
| 31 | 11 | `atsha204a` | Microchip ATSHA204A | `i2c` |
| 32 | 37 | `mxc6225xu` | MEMSIC MXC6225XU | `i2c` |
| 33 | 23 | `enc28j60` | Microchip ENC28J60 | `spi` |
| 34 | 49 | `rtc8564` | Epson RTC-8564 JE/NB | `i2c` |
| 35 | 60 | `xfp` | 10 Gigabit Small Form Factor Pluggable Module (XFP) | `i2c` |
| 36 | 56 | `tca6408a` | Texas Instruments TCA6408A | `i2c` |
| 37 | 57 | `usb_packet` | Universal Serial Bus (LS/FS) packet | `usb_signalling` |
| 38 | 14 | `cfp` | 100 Gigabit C form-factor pluggable | `mdio` |
| 39 | 46 | `pjon` | PJON | `pjon_link` |
| 40 | 2 | `ad79x0` | Analog Devices AD79x0 | `spi` |
| 41 | 32 | `mcp230xx` | Microchip MCP230XX | `i2c` |
| 42 | 20 | `edid` | Extended Display Identification Data | `i2c` |
| 43 | 40 | `nrf905` | Nordic Semiconductor nRF905 | `spi` |
| 44 | 54 | `ssi32` | Synchronous Serial Interface (32bit) | `spi` |
| 45 | 9 | `arm_itm` | ARM Instrumentation Trace Macroblock | `uart` |
| 46 | 21 | `eeprom24xx` | 24xx I²C EEPROM | `i2c` |
| 47 | 48 | `rgb_led_spi` | RGB LED string decoder (SPI) | `spi` |
| 48 | 26 | `jtag_stm32` | Joint Test Action Group / ST STM32 | `jtag` |
| 49 | 30 | `ltc26x7` | Linear Technology LTC26x7 | `i2c` |
| 50 | 53 | `spiflash` | SPI flash/EEPROM chips | `spi` |
| 51 | 58 | `usb_request` | Universal Serial Bus (LS/FS) transaction/request | `usb_packet` |
| 52 | 6 | `adxl345` | Analog Devices ADXL345 | `spi` |
| 53 | 29 | `ltc242x` | Linear Technology LTC242x | `spi` |
| 54 | 17 | `ds2408` | Maxim DS2408 | `onewire_network` |
| 55 | 44 | `pan1321` | Panasonic PAN1321 | `uart` |
| 56 | 16 | `ds1307` | Dallas DS1307 | `i2c` |
| 57 | 8 | `arm_etmv3` | ARM Embedded Trace Macroblock v3 | `uart` |
| 58 | 22 | `eeprom93xx` | 93xx Microwire EEPROM | `microwire` |
| 59 | 34 | `mlx90614` | Melexis MLX90614 | `i2c` |
| 60 | 7 | `amulet_ascii` | Amulet LCD ASCII | `uart` |
