# The fault matrix (pre-registration)

FACTORY_LOG F-011 b (Ahan, 2026-12-18). For every transmit protocol in
`docs/PROTOCOLS.md` that the crossbar can pass through: one core sends a
valid frame, a second core flips one chosen bit in-line with crossbar
v2's pass-through, the third core captures. The outside decoder (sigrok,
at the pinned commit) must decode the clean copy correctly and must
report or mis-decode the corrupted one, and the capture must show the
flip at the chosen cycle. Every protocol is reported.

This file fixes the rule, the line flipped in each protocol and a
prediction for each, before the matrix runs. It is committed and pushed
before any result is recorded; the results go in section 6 afterwards,
and nothing above section 6 changes after the push except as a dated
note in section 7 saying what changed and why.

## 1. The setup (one chip, three tiles; SEMANTICS 16 and 18)

- **Tile 0** runs the protocol's firmware with the message of its judge's
  `rtl_case()` (the case the nightly RTL run and the bench run use), with
  the judge's line models on its pins, exactly as in
  `test/test_catalogue.py`.
- **The pass-through.** The line under test (one pin, or both pins of a
  differential pair) is passed by PASS (0x74, 18.2) to `uio0` (and
  `uio1`) with the XOR bit set, those pins owned by tile 1, and to `uio2`
  (and `uio3`) without XOR: the *flipped* and the *clean* copy, both two
  cycles behind the source pad (18.1). The bench pin set (F-007) never
  uses `uio0` to `uio3`. A line on a `uo` pin reaches the crossbar through
  an outside wire from its pad to a free `ui` pin (`ui7` first); in the
  model the harness copies the pad's level each cycle, on a board it is a
  jumper.
- **Tile 1** runs `fw/fault_at.s` (ACT 0): it waits for the source's first
  change, then a delay the host gives in cycles, then writes the flip mask
  to its `uio` pins with one `OUTB` (both copies of a pair in the same
  cycle), holds it for a width the host gives, and clears it.
- **Tile 2** runs `fw/fault_at.s` (ACT 1): after its own delay it arms its
  capture engine on group 0 (`uio0` to `uio3`, the flipped and clean
  copies side by side), trigger mask 0, 190 entries at words 64 to 253,
  and halts so the engine has the memory port (CAPTURE.md 1).
- **The outside decoder** sees the recording the judge's `check()` writes,
  with the line under test replaced by its clean copy or by its flipped
  copy and every other pin as tile 0 and the models drove it.

`tools/faults.py` is the harness; it reads the table in section 4 from
this file.

## 2. The rule

1. **Scope.** Every protocol in PROTOCOLS.md with a judge that has an
   `rtl_case()`, where Keyer drives the chosen line: the line that carries
   the content the decoder shows. Tier 2's T42 to T60 get their row in
   section 4, chosen by these rules, in the commit that adds the protocol,
   before any fault run of it. The firmware from before the catalogue
   (PROTOCOLS.md's first table) is listed in section 5 with a line and a
   prediction; each runs once it has a case of the same form.
2. **Shared lines are not applicable.** A line in open-drain mode that
   another device also pulls low during the single-core run of the
   judge's `rtl_case()` is a wired-AND bus: the pass-through drives
   push-pull and carries one direction, so it cannot sit in-line between
   two ends that both drive (and 18.2 never passes a shared pin). This was
   decided from a survey of those single-core runs (each pin: driven by
   Keyer, open-drain, pulled low by another device), not from any fault
   run. An open-drain line only Keyer pulls is in scope. A push-pull line
   the two ends take turns on (USB, USB PD) is in scope; there the other
   end answers the clean line, so the flipped copy shows a corrupted
   packet followed by the answer to the uncorrupted one.
3. **The bit.** From a first run (tile 1 flips at a fixed early time, to
   measure `fault_at.s`'s overheads), take the clean copy of the line
   (the first line of a pair) and its changes from cycle 64 of the run on
   (earlier ones are start-up writes). The unit interval UI is the
   shortest gap between consecutive changes. The flip starts at the first
   change at or after the middle of the line's activity (halfway between
   its first and last change) that is at least 256 cycles after the
   line's first edge, and lasts UI cycles. On an NRZ line this is one bit;
   on a Manchester or biphase line, one half-bit; on a pulse-width or
   carrier line, the shortest pulse. The decoder is not consulted.
4. **Too fast.** A UI under 8 cycles at the run's clock is not
   applicable: tile 1's actions land on every second cycle, and the
   pass-through adds two.
5. **The clean copy.** The judge's own `check()` must pass on the clean
   copy. If it does not, the protocol is not applicable ("the
   pass-through breaks the clean copy"), with the judge's message.
6. **The outcome, from sigrok alone.** Every sigrok call the judge's
   `check()` makes on the clean copy is repeated on the flipped copy (the
   same stack, options and filter; the recording written the same way;
   for this the check runs from a copy of the judge compiled with its
   asserts stripped, in a second run identical to the first cycle for
   cycle). Then, in this order:
   - **crash**: a decoder fails on the flipped copy (an exception);
   - **caught**: the flipped copy gives an annotation the clean copy does
     not, in a row whose name matches `warn|err|invalid|fail|violation|
     bad|mismatch` or with a text containing one of the words error,
     invalid, warning, mismatch, wrong, bad, fail, failed, failure,
     violation, unexpected, missing, glitch, illegal, unknown;
   - **silent**: the annotations differ, with no such annotation (the
     decoder shows other content and does not say anything is wrong);
   - **masked**: the annotations are the same.
   A "caught" reads as "the protocol or the decoder has a check that
   covers that bit"; a "silent" as "nothing checks that bit", said per
   protocol in section 6. The judge's own verdict on the flipped copy (its
   line models, its timing checks) is reported beside it and does not
   change the outcome.
7. **The capture.** Tile 2's capture must show the two copies differing in
   exactly one span, at the cycle and for the number of cycles tile 1
   flipped (the capture's entries are two cycles behind the pads). Tile 1
   must land the flip within one cycle of the chosen start and width. A
   run where either fails is a harness or hardware fault, reported as
   such, not an outcome.

## 3. The prediction

Of the 88 catalogue rows in section 4 (tier 1, tier 2 to T41, and the
UART reference judge): 12 were run while the harness was being written,
before this file (section 7) and are not predictions. Of the other 76:
**caught 12, silent 43, masked 0, crash 0, not applicable 21** (20 by
rule 2, `aud` by rule 4). For tiers 2 and 3 to come, the prediction is
made in each row as it is added.

Overall expectation: the line protocols with a CRC, parity or checksum
that sigrok checks are caught; the register-access and display protocols
over SPI, and every protocol without a check, are silent; none is masked
except a line that is a carrier (`ir_nec`'s LED line); no decoder crashes
on a single flipped bit.

## 4. The table

Pins as in each judge's `rtl_case()`; OD marks an open-drain line.

| Protocol | Line | Pin | Prediction | Why |
|---|---|---|---|---|
| `ad5626` | `sdin` | sdin uo6 | silent (seen before this file: not a prediction) | DAC code word; no check |
| `ad79x0` | `sdata` | sdata uo5 | silent | conversion result; no check |
| `ade77xx` | `dout` | dout uo5 | silent | register read; the decoder checks nothing |
| `adf435x` | `data` | data uo6 | silent | register word; control bits may change the register shown |
| `adns5020` | `sdio` | sdio uio4 | silent | register traffic; no check |
| `am230x` | `sda` | sda uio4 OD | caught | checksum byte, which the decoder verifies |
| `arm_tpiu` | `swo` | swo uo5 | silent | formatter frames carry no check |
| `atsha204a` | - | - | n/a | SDA is open drain and the device pulls it (rule 2) |
| `aud` | `audata0` | audata0 uio4 | n/a | too fast: AUDATA changes every 4 cycles (rule 4) |
| `avr_isp` | `miso` | miso uo5 | silent | SPI answers; no check |
| `avr_pdi` | - | - | n/a | DATA is open drain and the programmer pulls it (rule 2) |
| `caliper` | `data` | data uio5 | silent | no check |
| `cc1101` | `si` | si uo6 | silent | register traffic; no check |
| `cec` | `cec` | cec uio4 OD | silent | no CRC or parity; an EOM or ACK bit may change the frame shown |
| `cfp` | - | - | n/a | MDIO is open drain and the host pulls it (rule 2) |
| `cjtag` | `tmsc` | tmsc uio4 | silent | no check; the flip changes the TAP state sequence shown |
| `dali` | `dali` | dali uio4 OD | silent | Manchester, no check; a half-bit flip may also be shown as a framing problem |
| `dcf77` | `data` | data uo5 | caught (seen before this file: not a prediction) | minute, hour and date parity bits, which the decoder verifies |
| `dmx512` | `dmx` | dmx uo5 | silent | no checksum; a start or stop bit hit gives a UART frame error |
| `ds243x` | - | - | n/a | 1-Wire is open drain and the device pulls it (rule 2) |
| `ds28ea00` | - | - | n/a | 1-Wire is open drain and the device pulls it (rule 2) |
| `dsi` | `dsi` | dsi uo5 | silent | Manchester frames without a check |
| `em4100` | `data` | data uo5 | caught | row and column parity, which the decoder verifies |
| `em4305` | `data` | data uo5 | caught | command parity, which the decoder verifies |
| `enc28j60` | `mosi` | mosi uo6 | silent | SPI commands; no check |
| `flexray` | `txd` | txd uo5 | caught (seen before this file: not a prediction) | header CRC and frame CRC, which the decoder verifies |
| `graycode` | `a` | a uo5 | silent | a quadrature step lost or added; no check |
| `hdcp` | - | - | n/a | SDA is open drain and the receiver pulls it (rule 2) |
| `i2s` | `sd` | sd uo7 | silent | PCM samples; no check |
| `ir_nec` | `led` | led uo5 | masked (seen before this file: not a prediction) | the line is the 38 kHz carrier: one carrier half-period inverted does not change the burst the decoder sees |
| `ir_rc5` | `ir` | ir uo5 | silent | Manchester, no check |
| `ir_rc6` | `ir` | ir uo5 | silent | Manchester, no check |
| `ir_sirc` | `ir` | ir uo5 | silent | pulse width code, no check |
| `jtag_ejtag` | `tdi` | tdi uo7 | silent | shifted data; no check |
| `lfast` | `data` | data uo5 | silent | the LFAST layer carries no check |
| `lin` | `lin` | lin uo5 | caught (seen before this file: not a prediction) | PID parity and checksum (and UART framing), which the decoders verify |
| `lm75` | - | - | n/a | SDA is open drain and the master pulls it (rule 2) |
| `maple_bus` | - | - | n/a | both lines are open drain and the peer drives them (rule 2) |
| `max72xx` | `din` | din uo6 | silent | register writes; no check |
| `mcp230xx` | - | - | n/a | SDA is open drain and the expander pulls it (rule 2) |
| `mdio` | - | - | n/a | MDIO is open drain and the station pulls it (rule 2) |
| `microwire` | `si` | si uo7 | silent | commands; no check |
| `midi` | `midi` | midi uo5 | silent | no check; the message shown changes |
| `miller` | `data` | data uo5 | silent | Miller code, no check |
| `modbus` | `sc` | sc uo5 | caught (seen before this file: not a prediction) | CRC-16 (and the UART's parity bit), which the decoders verify |
| `morse` | `key` | key uo5 | silent | a dot, dash or gap changes; no check |
| `mrf24j40` | `sdi` | sdi uo6 | silent | register traffic; no check |
| `mxc6225xu` | - | - | n/a | SDA is open drain and the master pulls it (rule 2) |
| `nes_gamepad` | `data` | data uo5 | silent | button bits; no check |
| `nrf24l01` | `mosi` | mosi uo6 | silent | SPI commands; no check |
| `nunchuk` | - | - | n/a | SDA is open drain and the master pulls it (rule 2) |
| `onewire_link` | - | - | n/a | 1-Wire is open drain and the master pulls it (rule 2) |
| `onewire_network` | - | - | n/a | 1-Wire is open drain and the device pulls it (rule 2) |
| `ook` | `data` | data uo5 | silent | no check |
| `ook_oregon` | `tx` | tx uo5 | caught | the sensor checksum, which the decoder verifies |
| `pca9571` | - | - | n/a | SDA is open drain and the master pulls it (rule 2) |
| `pjdl` | `pjdl` | pjdl uio4 | silent | the PJDL link layer carries no check |
| `pjon` | `line` | line uio4 | caught | CRC8 over the header and CRC8/CRC32 at the end, which the decoder verifies |
| `qi` | `qi` | qi uo5 | caught | per-byte parity and the packet checksum |
| `rc_encode` | `dout` | dout uo5 | silent | no check |
| `rfm12` | `sdi` | sdi uo6 | silent | SPI commands; no check |
| `rtc8564` | - | - | n/a | SDA is open drain and the master pulls it (rule 2) |
| `sae_j1850_vpw` | `data` | data uo5 | caught | CRC-8, which the decoder verifies |
| `sbus_futaba` | `sbus` | sbus uo5 | caught (seen before this file: not a prediction) | even parity per byte and the frame's fixed bytes |
| `sda2506` | `d` | d uio4 OD | silent | no check |
| `sdcard_sd` | `cmd` | cmd uio4 | caught | CRC7 on every command, which the decoder verifies |
| `sdcard_spi` | `mosi` | mosi uo7 | silent | the CRC field is not checked in SPI mode |
| `sdq` | `sdq` | sdq uio4 OD | silent | no check on the byte level the decoder shows |
| `seven_segment` | `a` | a uo5 | silent | a segment; the digit shown changes or becomes unknown |
| `sipi` | `txp` | txp uo5 | caught | the SIPI frame's CRC |
| `sle44xx` | - | - | n/a | I/O is open drain and the reader pulls it (rule 2) |
| `spdif` | `spdif` | spdif uio4 | silent (seen before this file: not a prediction) | a biphase half-cell flip; the decoder does not report coding errors |
| `st25r39xx_spi` | `mosi` | mosi uo6 | silent | SPI commands; no check |
| `st7735` | `mosi` | mosi uo6 | silent | display commands and data; no check |
| `stepper_motor` | `step` | step uo5 | silent | a step lost or added |
| `swim` | - | - | n/a | SWIM is open drain and the device pulls it (rule 2) |
| `t55xx` | `data` | data uo5 | silent | no check on the downlink the decoder shows |
| `tca6408a` | - | - | n/a | SDA is open drain and the expander pulls it (rule 2) |
| `tdm_audio` | `data` | data uo7 | silent | PCM samples; no check |
| `tlc5620` | `data` | data uo6 | silent | DAC words; no check |
| `uart` | `tx` | tx uo2 | silent (seen before this file: not a prediction) | 8N1: no parity |
| `usb_hid_keyboard` | `dp` + `dm` | dp uio4, dm uio5 | caught | PID check bits, CRC5/CRC16 and bit stuffing |
| `usb_packet` | `dp` + `dm` | dp uio4, dm uio5 | caught (seen before this file: not a prediction) | PID check bits, CRC5/CRC16 and bit stuffing |
| `usb_power_delivery` | `cc` | cc uio4 | caught | 4b5b symbols and CRC-32 |
| `wiegand` | `d1` | d1 uio5 OD | silent (seen before this file: not a prediction) | the 26-bit format's parity is not checked by the decoder |
| `x2444m` | `di` | di uo7 | silent (seen before this file: not a prediction) | commands and data; no check |
| `xfp` | - | - | n/a | SDA is open drain and the host pulls it (rule 2) |
| `xy2_100` | `x` | x uio6 | caught | the parity bit of every 20-bit frame |

## 5. Before the catalogue (cases to be written)

| Protocol | Line | Prediction | Why |
|---|---|---|---|
| SPI master (`fw/spi_master.s`) | MOSI | silent | no check |
| I2C controller (`fw/i2c_master.s`) | - | n/a | SDA open drain, the target pulls it (rule 2) |
| CAN 2.0A (`fw/can.s`) | TX | caught | CRC-15, stuffing and fixed-form fields, which the decoder verifies |
| JTAG (`fw/jtag_master.s`) | TDI | silent | no check |
| SWD (`fw/swd.s`) | SWDIO | caught | request and data parity, which the decoder verifies |
| PS/2 host (`fw/ps2_host.s`) | - | n/a | open drain, the device drives both lines (rule 2) |
| WS2812 (`fw/ws2812.s`) | DIN | silent | colour bits, no check |
| USB low-speed device (`fw/usb_ls_device.s`) | D+ + D- | caught | PID check bits, CRC and stuffing |
| 10BASE-T transmit (`fw/eth_10bt_tx.s`) | TD | n/a | too fast: 50 ns half-bits are 3 cycles at 60 MHz (rule 4) |

## 6. Results

(Empty until the matrix runs: one line per protocol, with the flip's
cycle and width, the capture's span, the outcome, the first differing
annotation and the judge's verdict.)

## 7. Notes

- **Run before this file (2026-12-18, 02:00 to 02:20 UTC), while the
  harness was written:** `uart` silent (`e` read as `d`), `lin` caught
  (UART frame error), `modbus` caught (parity error), `usb_packet` caught
  (SYNC error), `ad5626` silent, `wiegand` silent (a bit lost), `spdif`
  silent, `flexray` caught (frame CRC), `ir_nec` masked, `sbus_futaba`
  caught (invalid data), `x2444m` silent, `dcf77` caught (minute parity).
  Their rows carry these as the "prediction" and say so; they are not
  counted as predictions. Changes made to the harness after seeing them,
  before this file: each run builds a fresh `rtl_case()` (the judges'
  line models keep state, which made `modbus` and `usb_packet` fail the
  clean copy); the outcome comes from sigrok's annotations alone, paired
  call by call through an assert-free copy of the judge (in `flexray` the
  judge's own receiver model rejected the flipped copy before sigrok ran,
  so the judge's verdict could not say what sigrok did). The bit rule,
  the thresholds and rule 2 were not changed.
