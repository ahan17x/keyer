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
| `adxl345` | `miso` | miso uo5 | silent | read data on MISO, no check; a flip outside a read's data bytes is not decoded (masked) |
| `am230x` | `sda` | sda uio4 OD | caught | checksum byte, which the decoder verifies |
| `amulet_ascii` | `din` | din uo5 | silent | the judge's display model answers on DOUT, which Keyer does not drive; rule 3's change, located on a clean single-core run with the decoder not consulted, is the start bit of the string's first character 'H' (48h), and the frames are 11 bit times apart, so a receiver starts on bit 0's edge one bit late and reads A4h with its stop bit on the idle line: a different character, no framing error, and the Amulet commands carry no checksum |
| `arm_etmv3` | `swo` | swo uo5 | caught | rule 3's change falls on the stop bit of wire byte 9 (35h, the first branch byte; located on a clean single-core run, the decoder not consulted), so uart reports a frame error |
| `arm_itm` | `swo` | swo uo5 | silent | ITM packets over a UART without parity: a data bit changes a character; the flip lands on the first change after the middle, which is more often a data bit than a start bit |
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
| `ds1307` | - | - | n/a | SDA is open drain and the controller pulls it (rule 2) |
| `ds2408` | - | - | n/a | 1-Wire is open drain and the master pulls it (rule 2) |
| `ds243x` | - | - | n/a | 1-Wire is open drain and the device pulls it (rule 2) |
| `ds28ea00` | - | - | n/a | 1-Wire is open drain and the device pulls it (rule 2) |
| `dsi` | `dsi` | dsi uo5 | silent | Manchester frames without a check |
| `edid` | - | - | n/a | SDA is open drain and the master pulls it (rule 2) |
| `eeprom24xx` | - | - | n/a | SDA is open drain and the EEPROM pulls it (rule 2) |
| `eeprom93xx` | `so` | so uio4 | silent | read words on SO (push-pull while Keyer drives it, released otherwise; only Keyer drives it); Microwire and the 93xx decoder have no check, so a data bit changes a word |
| `em4100` | `data` | data uo5 | caught | row and column parity, which the decoder verifies |
| `em4305` | `data` | data uo5 | caught | command parity, which the decoder verifies |
| `enc28j60` | `mosi` | mosi uo6 | silent | SPI commands; no check |
| `flexray` | `txd` | txd uo5 | caught (seen before this file: not a prediction) | header CRC and frame CRC, which the decoder verifies |
| `graycode` | `a` | a uo5 | silent | a quadrature step lost or added; no check |
| `hdcp` | - | - | n/a | SDA is open drain and the receiver pulls it (rule 2); out of the entry since 2026-12-21 (F-013: T27 is listed as "other") |
| `i2s` | `sd` | sd uo7 | silent | PCM samples; no check |
| `ir_nec` | `led` | led uo5 | masked (seen before this file: not a prediction) | the line is the 38 kHz carrier: one carrier half-period inverted does not change the burst the decoder sees |
| `ir_rc5` | `ir` | ir uo5 | silent | Manchester, no check |
| `ir_rc6` | `ir` | ir uo5 | silent | Manchester, no check |
| `ir_sirc` | `ir` | ir uo5 | silent | pulse width code, no check |
| `jtag_ejtag` | `tdi` | tdi uo7 | silent | shifted data; no check |
| `jtag_master` | `tdi` | tdi uo5 | silent | no check (`fw/jtag_master.s`; registered in section 5, be81fdf) |
| `jtag_stm32` | `tdi` | tdi uo7 | silent | no check on TDI (IR, DPACC/APACC request, BYPASS bits); a flipped IR bit names another instruction, which the decoder shows without a warning as far as its source reads |
| `lfast` | `data` | data uo5 | silent | the LFAST layer carries no check |
| `lin` | `lin` | lin uo5 | caught (seen before this file: not a prediction) | PID parity and checksum (and UART framing), which the decoders verify |
| `lm75` | - | - | n/a | SDA is open drain and the master pulls it (rule 2) |
| `ltc242x` | `sdo` | sdo uio6 | silent | conversion result bits, no check |
| `ltc26x7` | - | - | n/a | SDA open drain, the DAC pulls it for every ACK (rule 2) |
| `maple_bus` | - | - | n/a | both lines are open drain and the peer drives them (rule 2) |
| `max72xx` | `din` | din uo6 | silent | register writes; no check |
| `mcp230xx` | - | - | n/a | SDA is open drain and the expander pulls it (rule 2) |
| `mdio` | - | - | n/a | MDIO is open drain and the station pulls it (rule 2) |
| `microwire` | `si` | si uo7 | silent | commands; no check |
| `midi` | `midi` | midi uo5 | silent | no check; the message shown changes |
| `miller` | `data` | data uo5 | silent | Miller code, no check |
| `mlx90614` | `sda` | sda uio5 OD | silent | the judge's `rtl_case()` has no device (every byte NACKed), so only Keyer pulls SDA (rule 2 in scope); rule 3's change, located on a clean single-core run with the decoder not consulted, is bit 5 of the low data byte after Sr (D2h becomes F2h; the flip ends 2 cycles after SCL falls, so no START or STOP); the decoder does not check the PEC |
| `modbus` | `sc` | sc uo5 | caught (seen before this file: not a prediction) | CRC-16 (and the UART's parity bit), which the decoders verify |
| `morse` | `key` | key uo5 | silent | a dot, dash or gap changes; no check |
| `mrf24j40` | `sdi` | sdi uo6 | silent | register traffic; no check |
| `mxc6225xu` | - | - | n/a | SDA is open drain and the master pulls it (rule 2) |
| `nes_gamepad` | `data` | data uo5 | silent | button bits; no check |
| `nrf24l01` | `mosi` | mosi uo6 | silent | SPI commands; no check |
| `nrf905` | `mosi` | mosi uo6 | silent | SPI commands and payload; no check (the decoder's two warnings cannot fire, KT43) |
| `nunchuk` | - | - | n/a | SDA is open drain and the master pulls it (rule 2) |
| `onewire_link` | - | - | n/a | 1-Wire is open drain and the master pulls it (rule 2) |
| `onewire_network` | - | - | n/a | 1-Wire is open drain and the device pulls it (rule 2) |
| `ook` | `data` | data uo5 | silent | no check |
| `ook_oregon` | `tx` | tx uo5 | caught | the sensor checksum, which the decoder verifies |
| `pan1321` | `tx` | tx uo5 | silent | the flip lands in the JSDA data, which has no check (a flip in the length digits would give the decoder's length-mismatch warning) |
| `pca9571` | - | - | n/a | SDA is open drain and the master pulls it (rule 2) |
| `pjdl` | `pjdl` | pjdl uio4 | silent | the PJDL link layer carries no check |
| `pjon` | `line` | line uio4 | caught | CRC8 over the header and CRC8/CRC32 at the end, which the decoder verifies |
| `qi` | `qi` | qi uo5 | caught | per-byte parity and the packet checksum |
| `rc_encode` | `dout` | dout uo5 | silent | no check |
| `rfm12` | `sdi` | sdi uo6 | silent | SPI commands; no check |
| `rgb_led_spi` | `mosi` | mosi uo6 | silent | colour bytes; no check |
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
| `spi_master` | `mosi` | mosi uo4 | silent | no check (`fw/spi_master.s`; registered in section 5, be81fdf) |
| `spiflash` | `mosi` | mosi uo6 | silent | no check on MOSI (command, address, data); a flipped command bit could name another command, which the decoder may show as unknown |
| `ssi32` | `mosi` | mosi uo6 | silent | the decoder checks no CRC |
| `st25r39xx_spi` | `mosi` | mosi uo6 | silent | SPI commands; no check |
| `st7735` | `mosi` | mosi uo6 | silent | display commands and data; no check |
| `stepper_motor` | `step` | step uo5 | silent | a step lost or added |
| `swd` | `swdio` | swdio uio4 | silent | the flip lands in DPIDR's data, driven by the target; the decoder marks a data-parity error only with a `parity` annotation whose text is the two parity bits, which rule 6 does not count (`fw/swd.s` with SWDIO on uio4; registered in section 5, be81fdf, as caught, changed before this run after reading the decoder's annotations) |
| `swim` | - | - | n/a | SWIM is open drain and the device pulls it (rule 2) |
| `t55xx` | `data` | data uo5 | silent | no check on the downlink the decoder shows |
| `tca6408a` | - | - | n/a | SDA is open drain and the expander pulls it (rule 2) |
| `tdm_audio` | `data` | data uo7 | silent | PCM samples; no check |
| `tlc5620` | `data` | data uo6 | silent | DAC words; no check |
| `uart` | `tx` | tx uo2 | silent (seen before this file: not a prediction) | 8N1: no parity |
| `usb_hid_keyboard` | `dp` + `dm` | dp uio4, dm uio5 | caught | PID check bits, CRC5/CRC16 and bit stuffing |
| `usb_ls_device` | `dp` + `dm` | dp uio4, dm uio5 | caught | PID check bits, CRC5/CRC16 and bit stuffing (`fw/usb_ls_device.s` with the pair on uio4/uio5; registered in section 5, be81fdf) |
| `usb_packet` | `dp` + `dm` | dp uio4, dm uio5 | caught (seen before this file: not a prediction) | PID check bits, CRC5/CRC16 and bit stuffing |
| `usb_power_delivery` | `cc` | cc uio4 | caught | 4b5b symbols and CRC-32 |
| `usb_request` | `dp` + `dm` | dp uio4, dm uio5 | caught | PID check bits, CRC5/CRC16 and bit stuffing |
| `wiegand` | `d1` | d1 uio5 OD | silent (seen before this file: not a prediction) | the 26-bit format's parity is not checked by the decoder |
| `ws2812` | `din` | din uo2 | silent | colour bits, no check (`fw/ws2812.s`; registered in section 5, be81fdf) |
| `x2444m` | `di` | di uo7 | silent (seen before this file: not a prediction) | commands and data; no check |
| `xfp` | - | - | n/a | SDA is open drain and the host pulls it (rule 2) |
| `xy2_100` | `x` | x uio6 | caught | the parity bit of every 20-bit frame |

## 5. Before the catalogue (cases to be written)

Rows whose case exists in `tools/fault_cases/` are in section 4 too, with
the prediction registered here: `spi_master`, `ws2812`, `jtag_master`
(2026-12-18). CAN and SWD drive uio0, one of the rig's pass-through pins
(tools/faults.py `FLIP`), and SWD and USB need the other side modelled.
`swd` (2026-12-18) moves SWDIO to uio4 with -D and runs against
tools/protomodels_swd.py; its section 4 prediction is silent, not the
caught below, changed before its run once the `swd` decoder's annotations
were read (no error row; a data-parity error is a `parity` annotation
whose text is two digits). `usb_ls_device` (2026-12-18) moves the pair to
uio4/uio5 (DP, DM and USBCFG with -D) and runs one GET_DESCRIPTOR against
tools/protomodels_usb_host.py. CAN has no case: every frame needs a
receiver to pull the open-drain bus low in the ACK slot
(tools/test_fw_can.py `test_model_node_receives_and_acks`), so by rule 2
it is not applicable, not the caught below.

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

Run on the golden model with `tools/faults.py` on 2026-12-18: all 88 rows
from 02:22 to 02:34 UTC (started five seconds after this file was
committed, be81fdf), then from 02:40 the 25 rows that the two harness
fixes of section 7 touch, again. No run was a harness or hardware fault in the
sense of rule 7: in every row that produced a flip, tile 1 landed it
within one cycle of the chosen start and width, and tile 2's capture
showed the two copies differing in exactly that one span.

### 6.1 Against the prediction

Of the 76 counted rows:

| Outcome | Predicted | Result |
|---|---|---|
| caught | 12 | 11 |
| silent | 43 | 36 |
| masked | 0 | 7 |
| crash | 0 | 0 |
| not applicable | 21 | 22 |

59 of the 76 rows came out as predicted. The 17 that did not:

- **Predicted caught, silent (4).** `am230x`: the flipped bit ended the
  frame early; the decoder showed one byte and dropped the rest without
  an annotation, so its checksum check never ran. `pjon`: the flip split
  the frame in two at the link layer; the `pjon` layer annotated the
  first 6 bytes as a frame although its LENGTH field says 13, with no
  warning, and the remaining bytes as a frame with no annotation at all
  (an upstream report candidate, section 7). `qi`: the packet vanished
  from the decode, with no annotation. `sdcard_sd`: the decoder shows
  each command's CRC7 but does not check it; the prediction misread it.
- **Predicted silent, caught (5).** The check that caught the flip was
  not the protocol's own but a layer's or a timing rule's: `arm_tpiu`
  and `dmx512` (the UART layer's frame error), `cec` (invalid pulse
  timing), `ir_sirc` (wrong bit count), `nrf24l01` (unknown command).
- **Masked (7, none predicted).** In `microwire` the rule-3 change was SI
  returning to idle after the frame's last SK edge, so no bit was
  flipped that anyone samples; `adns5020`, `nes_gamepad` and `sdq` behave
  the same (one change later each is silent, 6.4), not checked one by
  one. `em4305` and `t55xx` (predicted caught and silent) flip their
  line's carrier: the line is the 125 kHz field and UI is half a
  carrier period, which the decoder does not see at any of the next 8
  changes either. `ook_oregon` (predicted caught): UI is the shortest
  pulse, 122 cycles; caught (Manchester error) 5 changes later.
- **Not applicable, predicted otherwise (1).** `rfm12`: the
  pass-through's two-cycle latency puts the copy of SDI on the SCK edge
  (UI 10 cycles at the judge's clock), so the clean copy fails the
  judge's 5 ns set-up check (rule 5): too fast for the pass-through.

`usb_hid_keyboard` (predicted caught) is caught; its first run read "not
applicable" through a harness fault (section 7).

### 6.2 What the rows say

- **Caught (11 counted, 17 with the rows run before the file):** the
  protocol's own check (`flexray` frame CRC, `usb_packet` and
  `usb_hid_keyboard` CRC16 or SYNC, `usb_power_delivery` and `sipi` CRC,
  `dcf77` minute parity, `em4100` column parity, `xy2_100` parity,
  `sbus_futaba` invalid data), or a lower layer's framing or parity or a
  timing rule (`lin`, `arm_tpiu` and `dmx512` UART frame error, `modbus`
  UART parity, `cec` and `sae_j1850_vpw` pulse timing, `ir_sirc` bit
  count, `nrf24l01` unknown command).
- **Silent (36 counted):** the decoder shows a different value and
  nothing else. These protocols have no error check for that bit, or
  (`am230x`, `pjon`, `qi`) have one that the corrupted frame never
  reached.
- **Masked (7):** the flipped span did not reach a bit the decoder
  reads (6.1).
- **Not applicable (22 counted):** 20 by rule 2 (a shared open-drain line
  the other device also pulls: I2C, 1-Wire, MDIO, SWIM and others),
  `aud` by rule 4 (UI 4 cycles), `rfm12` by rule 5 (above).
- **Crash: none.** No decoder raised on a single flipped bit.

### 6.3 Every row

The flip and the capture are in cycles from tile 0's first running
cycle; the capture column is where tile 2's recording shows the copies
differ, and the number of entries recorded. "What sigrok showed" is the
first annotation that differs, or the reason the row is not applicable.

| Protocol | Line | Outcome | Predicted | Flip (cycle + width) | Capture (start + width) | What sigrok showed | The judge on the flipped copy |
|---|---|---|---|---|---|---|---|
| `ad5626` | sdin | **silent** | silent (seen) | 7068 + 240 | 7068 + 240 (15 entries) | decoded differently, no error annotation: [('ad5626-1', 'voltage', '0.604V'), ('spi-1', 'MOSI transfers', '25C')] | fail sent ['4.095V', '0.000V', '2.652V'], sigrok read ['4.095V', '0.000V', '0.604V'] |
| `ad79x0` | sdata | **silent** | silent | 7928 + 300 | 7928 + 300 (12 entries) | decoded differently, no error annotation: [('ad79x0-1', 'Voltages', '2.236000V'), ('spi-1', 'MISO transfers', '8BC')] | fail conversion 1: sent ('Normal Mode', '2.748000V', 'Complete conversion'), sigrok read ('Normal Mode', '2.2… |
| `ade77xx` | dout | **silent** | silent | 19448 + 240 | 19448 + 240 (11 entries) | decoded differently, no error annotation: [('spi-1', 'MISO transfers', '00 02'), ('ade77xx-1', 'Reads', 'CHKSUM: 0x2')] | fail sigrok read ['Version: 0x5a', 'OPMODE: 0x4', 'AVRMS: 0x1234c7', 'CHKSUM: 0x2', 'LINECYC: 0xa55a', 'AWATT… |
| `adf435x` | data | **silent** | silent | 14766 + 300 | 14766 + 300 (21 entries) | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', '08 00 00 C9'), ('adf435x-1', 'Register writes', 'Phase: 0')] | fail word 1: sent ('08 00 80 C9', ('MOD: 25', 'Phase Adjust: Off', 'Phase: 1', 'Prescalar: 8/9', 'Register: 1… |
| `adns5020` | sdio | **masked** | silent | 7380 + 240 | 7380 + 240 (13 entries) | sigrok's annotations are the same on both copies | pass  |
| `adxl345` | miso | **silent** | silent | 20410 + 234 | 20410 + 234 (24 entries) | decoded differently, no error annotation: [('spi-1', 'MISO transfers', '00 4B 64 79 65 72 21'), ('adxl345-1', 'Data', 'X: 0x644B')] | fail transaction 2: sent {'op': 'READ', 'mb': True, 'addr': 50, 'regs': ['DATAX0', 'DATAX1', 'DATAY0', 'DATAY… |
| `am230x` | sda | **silent** | caught | 7468 + 54 | 7468 + 54 (58 entries) | decoded differently, no error annotation: [('am230x-1', 'Results', 'Humidity: 50.0 %'), ('am230x-1', 'Bytes', 'Byte: 0xf4')] | fail sigrok read [(b'\x01', None, None, False, False)], expected [(b'\x01\xf4\x80-\xa2', 'Humidity: 50.0 %', … |
| `amulet_ascii` | din | **silent** | silent | 17826 + 520 | 17826 + 520 (33 entries) | decoded differently, no error annotation: [('amulet_ascii-1', 'Bits', '¤'), ('amulet_ascii-1', 'Fields', 'Value: ¤i')] | fail uart DIN: sent d73132486900, sigrok read d73132a46900 |
| `arm_etmv3` | swo | **caught** | caught | 47946 + 520 | 47946 + 520 (49 entries) | uart-1 RX warnings: Frame error | fail warning or error annotations: [Ann(start=799084.0, end=807767.0, pd='uart-1', row='RX warnings', text='F… |
| `arm_itm` | swo | **silent** | silent | 26344 + 104 | 26344 + 104 (23 entries) | decoded differently, no error annotation: [('arm_itm-1', 'DWT watchpoints', 'Watchpoint 0: Read data 0xef'), ('uart-1', 'RX data', '85')] | fail sent ['1: "Keyer"', '1: 0xbeef'], sigrok read ['Watchpoint 0: Read data 0xef'] |
| `arm_tpiu` | swo | **caught** | silent | 26796 + 260 | 26796 + 260 (47 entries) | uart-1 RX warnings: Frame error | fail ['uart-1 RX warnings: Frame error', 'uart-1 RX warnings: Frame error', "sent ['05:4b', '05:65', '22:79',… |
| `atsha204a` | - | **n/a** | n/a | - | - | SDA is open drain and the device pulls it (rule 2) |  |
| `aud` | audata0 | **n/a** | n/a | - | - | too fast: unit interval 4 cycles (under 8) |  |
| `avr_isp` | miso | **silent** | silent | 51296 + 480 | 51296 + 480 (32 entries) | decoded differently, no error annotation: [('avr_isp-1', 'Commands', 'Part family / memory size: 0x13'), ('spi-1', 'MISO data', '13')] | fail avr_isp read 5 commands for 5; first difference at 2: read 'Part family / memory size: 0x13', sent 'Part… |
| `avr_pdi` | - | **n/a** | n/a | - | - | DATA is open drain and the programmer pulls it (rule 2) |  |
| `caliper` | data | **silent** | silent | 9032 + 720 | 9032 + 720 (10 entries) | decoded differently, no error annotation: [('caliper-1', 'Measurements', '-82.49mm')] | fail ["24 CLK rising edges for 1 packets; read ['102039'], sent ['103039']", "sent ['-123.45mm'], sigrok read… |
| `cc1101` | si | **silent** | silent | 10292 + 248 | 10292 + 248 (16 entries) | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', '8F 00'), ('cc1101-1', 'Data', 'Read: FREQ0 (0F) = B1')] | fail sent [('Burst write', 13, (16, 177, 59)), ('Read', 14, (177,)), ('Status read', 49, (20,)), ('Strobe', 5… |
| `cec` | cec | **caught** | silent | 45614 + 300 | 45614 + 300 (69 entries) | cec-1 Warnings: Invalid pulse: Wrong timing | fail sigrok's cec decoder warns: ['Invalid pulse: Wrong timing', 'Expected START: BIT found', 'Expected START… |
| `cfp` | - | **n/a** | n/a | - | - | MDIO is open drain and the host pulls it (rule 2) |  |
| `cjtag` | tmsc | **silent** | silent | 34736 + 300 | 34736 + 300 (36 entries) | decoded differently, no error annotation: [('cjtag-1', 'Bitstrings (TDI)', 'DR TDI: 0100101 (0x25), 7 bits'), ('cjtag-1', 'Bitstrings (TDO)', 'DR TDO… | fail decoder problems: [Ann(start=411400.0, end=1131400.0, pd='cjtag-1', row='Bitstrings (TDI)', text='DR TDI… |
| `dali` | dali | **silent** | silent | 8532 + 500 | 8532 + 500 (23 entries) | decoded differently, no error annotation: [('dali-1', 'Raw data', 'Raw data: FE'), ('dali-1', 'Fields', 'Arc Power Level')] | fail sent ['Startbit: 1', 'Raw data: FF', 'Raw data: 05'], sigrok read ['Startbit: 1', 'Raw data: FE', 'Raw d… |
| `dcf77` | data | **caught** | caught (seen) | 60774 + 200 | 60774 + 200 (64 entries) | dcf77-1 Fields: Minute parity: INVALID! | fail minute 0: bits differ at [28] / minute 0: fields differ: [('Minute parity: INVALID!', 'Minute parity: OK… |
| `dmx512` | dmx | **caught** | silent | 6110 + 48 | 6110 + 48 (50 entries) | dmx512-1 Errors: Invalid frame | fail [Ann(start=473167.0, end=517167.00000000006, pd='dmx512-1', row='Errors', text='Invalid frame'), Ann(sta… |
| `ds1307` | - | **n/a** | n/a | - | - | SDA is open drain and the controller pulls it (rule 2) |  |
| `ds2408` | - | **n/a** | n/a | - | - | 1-Wire is open drain and the master pulls it (rule 2) |  |
| `ds243x` | - | **n/a** | n/a | - | - | 1-Wire is open drain and the device pulls it (rule 2) |  |
| `ds28ea00` | - | **n/a** | n/a | - | - | 1-Wire is open drain and the device pulls it (rule 2) |  |
| `dsi` | dsi | **silent** | silent | 8956 + 208 | 8956 + 208 (32 entries) | decoded differently, no error annotation: [('dsi-1', 'Fields', 'Level: 0%'), ('dsi-1', 'Raw data', 'Data: 00')] | fail sent a500ff, sigrok read a5ff |
| `edid` | - | **n/a** | n/a | - | - | SDA is open drain and the master pulls it (rule 2) |  |
| `eeprom24xx` | - | **n/a** | n/a | - | - | SDA is open drain and the EEPROM pulls it (rule 2) |  |
| `eeprom93xx` | so | **silent** | silent | 13118 + 240 | 13118 + 240 (23 entries) | decoded differently, no error annotation: [('eeprom93xx-1', 'Data', 'Data: 0x7964')] | fail READ 0: sent address 0xa5 words ['0x4b65', '0x7965', '0x7239', '0x33a5'], sigrok read ('0xa5', ['0x4b65', '0x7964', '0x7239', '0x33a5']) |
| `em4100` | data | **caught** | caught | 17732 + 256 | 17732 + 256 (53 entries) | em4100-1 Fields: Column parity 4: ERROR | fail ['the transmission from 1092 us does not end with the line going high at the end of a bit', 'no mid-bit … |
| `em4305` | data | **masked** | caught | 66994 + 24 | 66994 + 24 (190 entries) | sigrok's annotations are the same on both copies | pass  |
| `enc28j60` | mosi | **silent** | silent | 7814 + 60 | 7814 + 60 (70 entries) | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', '5F 00'), ('enc28j60-1', 'Fields', 'Data 0x00')] | fail decoded 5 commands (bank selects aside), expected 5; first difference at 1: got [('Write Control Registe… |
| `flexray` | txd | **caught** | caught (seen) | 2708 + 24 | 2708 + 24 (51 entries) | flexray-1 Fields: Frame CRC: 0x17C861 (bad) | fail receiver model read [(Frame(reserved=0, ppi=0, nf=1, sync=1, startup=0, fid=677, length=5, hcrc=1293, cy… |
| `graycode` | a | **silent** | silent | 7224 + 600 | 7224 + 600 (10 entries) | decoded differently, no error annotation: [('graycode-1', 'Averages', '11.0 µs, 90.9 kHz'), ('graycode-1', 'Intervals', '20.0 µs, 50.0 kHz')] | fail sigrok's count row differs from the moves sent: 24 positions read, 24 expected; first difference at posi… |
| `hdcp` | - | **n/a** | n/a | - | - | SDA is open drain and the receiver pulls it (rule 2) |  |
| `i2s` | sd | **silent** | silent | 1218 + 24 | 1218 + 24 (6 entries) | decoded differently, no error annotation: [('i2s-1', 'right', 'Right channel: 00003fff')] | fail sent [(19301, 31077), (32768, 32767), (65535, 1)], the edges read [(19301, 31077), (32768, 16383), (6553… |
| `ir_nec` | led | **masked** | masked (seen) | 34086 + 8 | 34086 + 8 (190 entries) | sigrok's annotations are the same on both copies | pass  |
| `ir_rc5` | ir | **silent** | silent | 3788 + 222 | 3788 + 222 (13 entries) | decoded differently, no error annotation: [('ir_rc5-1', 'Bits', '1'), ('ir_rc5-1', 'Fields', 'Startbit1: 1')] | fail sent (S1, S2, T, A, C) [(1, 1, 1, 5, 53)], sigrok read [] |
| `ir_rc6` | ir | **silent** | silent | 125038 + 4800 | 125038 + 4800 (76 entries) | decoded differently, no error annotation: [('ir_rc6-1', 'Fields', 'Address: 4B'), ('ir_rc6-1', 'Fields', 'Data: 65')] | fail ['uo5: frame at cycle 238: data bit 3 is not bi-phase (cells [1, 1])'] |
| `ir_sirc` | ir | **caught** | silent | 36016 + 1200 | 36016 + 1200 (27 entries) | ir_sirc-1 Warnings: Error: incorrect bits count 9 | fail ['frame at 1808 us: space of 1800.0 us, not 600', 'uo5 carries 1 frames [[0, 1, 0, 1, 1, 0, 0, 0, 1, 1, … |
| `jtag_ejtag` | tdi | **silent** | silent | 17558 + 246 | 17558 + 246 (22 entries) | decoded differently, no error annotation: [('jtag-1', 'Bitstrings (TDI)', 'DR TDI: 10000000000000001000000000000000 (0x80008000), 32 bits')] | fail sigrok read something else: / Bitstrings (TDI): 6 read, 6 expected; first difference at 2: read 'DR TDI:… |
| `jtag_master` | tdi | **silent** | silent | 3974 + 120 | 3974 + 120 (19 entries) | decoded differently, no error annotation: [('jtag-1', 'Bitstrings (TDI)', 'DR TDI: 00010010001101000101111001111000 (0x12345e78), 32 bits')] | fail sent ['11110', '00010010001101000101011001111000'], sigrok read ['11110', '00010010001101000101111001111… |
| `jtag_stm32` | tdi | **masked** | silent | 14952 + 180 | 14952 + 180 (45 entries) | sigrok's annotations are the same on both copies | pass  |
| `lfast` | data | **silent** | silent | 588 + 12 | 588 + 12 (29 entries) | decoded differently, no error annotation: [('lfast-1', 'Fields', '7D')] | fail sent [['64 bit / 8 byte', 'Data Channel A', '1', '4B', '65', '79', '65', '72', '2E', '4C', '46', 'No LVD… |
| `lin` | lin | **caught** | caught (seen) | 4384 + 104 | 4384 + 104 (30 entries) | lin-1 Errors: Checksum invalid | fail error or warning annotations: [Ann(start=3681080.0, end=4097760.0, pd='lin-1', row='Errors', text='Check… |
| `lm75` | - | **n/a** | n/a | - | - | SDA is open drain and the master pulls it (rule 2) |  |
| `ltc242x` | sdo | **silent** | silent | 67904 + 28 | 67904 + 28 (10 entries) | decoded differently, no error annotation: [('ltc242x-1', 'CH0 voltages', '1.115830V'), ('spi-1', 'MISO transfers', '2B E6 F5')] | fail sent [('CH0 voltages', '1.118760V')], sigrok read [('CH0 voltages', '1.115830V')] |
| `ltc26x7` | - | **n/a** | n/a | - | - | SDA open drain, the DAC pulls it for every ACK (rule 2) |  |
| `maple_bus` | - | **n/a** | n/a | - | - | both lines are open drain and the peer drives them (rule 2) |  |
| `max72xx` | din | **silent** | silent | 5042 + 120 | 5042 + 120 (15 entries) | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', '00 4B'), ('max72xx-1', 'Commands', 'No-op')] | fail sent ['Shutdown: off', 'Scan limit: 8', 'Digit 1: 4B', 'Intensity: 8'] / sigrok read ['Shutdown: off', '… |
| `mcp230xx` | - | **n/a** | n/a | - | - | SDA is open drain and the expander pulls it (rule 2) |  |
| `mdio` | - | **n/a** | n/a | - | - | MDIO is open drain and the station pulls it (rule 2) |  |
| `microwire` | si | **masked** | silent | 14900 + 240 | 14900 + 240 (33 entries) | sigrok's annotations are the same on both copies | pass  |
| `midi` | midi | **silent** | silent | 4878 + 128 | 4878 + 128 (19 entries) | decoded differently, no error annotation: [('midi-1', 'Normal', 'UNHANDLED DATA: 0x90 0x3c'), ('midi-1', 'Normal', 'Channel 5: pitch bend change 0x43… | fail warning/error annotations: [('midi-1', 'Normal', 'UNHANDLED DATA: 0x90 0x3c')] / uart layer: expected 90… |
| `miller` | data | **silent** | silent | 20374 + 150 | 20374 + 150 (49 entries) | decoded differently, no error annotation: [('miller-1', 'Bitstrings', '0110 1001 0110 100'), ('miller-1', 'Bitstrings', '0')] | fail sent ['001100100', '01101001011010011011001111001010011010100111010'], sigrok read ['001100100', '011010… |
| `mlx90614` | sda | **silent** | silent | 21020 + 480 | 21020 + 480 (37 entries) | decoded differently, no error annotation: [('i2c-1', 'Address/data', 'Data write: F2'), ('mlx90614-1', 'Temperature / K', 'Temperature: 301.80 K')] | fail sent ['Temperature: 301.16 K'], mlx90614 showed ['Temperature: 301.80 K'] |
| `modbus` | sc | **caught** | caught (seen) | 60514 + 250 | 60514 + 250 (46 entries) | uart-1 RX data: Parity error | fail ([Ann(start=12815420.0, end=12867510.0, pd='uart-1', row='RX data', text='Parity error')], []) |
| `morse` | key | **silent** | silent | 41786 + 1000 | 41786 + 1000 (29 entries) | decoded differently, no error annotation: [('morse-1', 'Words', 'keyee'), ('morse-1', 'Times', '0.24')] | fail 42 edges on the key line after the start; the text needs 44 (22 marks) |
| `mrf24j40` | sdi | **silent** | silent | 13114 + 240 | 13114 + 240 (13 entries) | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', '80 10 02'), ('mrf24j40-1', 'Writes', 'TX:0x0: 0x2')] | fail accesses differ at 2: sigrok read ['TX:0x0: 0x2', 'TXNCON: 0x1'], expected ['TX:0x1: 0x2', 'TXNCON: 0x1'… |
| `mxc6225xu` | - | **n/a** | n/a | - | - | SDA is open drain and the master pulls it (rule 2) |  |
| `nes_gamepad` | data | **masked** | silent | 16688 + 720 | 16688 + 720 (13 entries) | sigrok's annotations are the same on both copies | pass  |
| `nrf24l01` | mosi | **caught** | silent | 31866 + 240 | 31866 + 240 (20 entries) | nrf24l01-1 Warnings: unknown command | fail warning annotations: [('nrf24l01-1', 'Warnings', 'unknown command'), ('nrf24l01-1', 'Warnings', 'excess … |
| `nrf905` | mosi | **silent** | silent | 2890 + 80 | 2890 + 80 (21 entries) | decoded differently, no error annotation: [('nrf905-1', 'Transmitted data', 'Write TX payload.: 0B 59 ')] | fail annotation 6: sigrok shows ('Transmitted data', 'Write TX payload.: 0B 59 '), expected ('Transmitted dat… |
| `nunchuk` | - | **n/a** | n/a | - | - | SDA is open drain and the master pulls it (rule 2) |  |
| `onewire_link` | - | **n/a** | n/a | - | - | 1-Wire is open drain and the master pulls it (rule 2) |  |
| `onewire_network` | - | **n/a** | n/a | - | - | 1-Wire is open drain and the device pulls it (rule 2) |  |
| `ook` | data | **silent** | silent | 5992 + 122 | 5992 + 122 (37 entries) | decoded differently, no error annotation: [('ook-1', 'Man 1111', 'E'), ('ook-1', 'Man 1111', 'E')] | fail decoder problems: [Ann(start=25432000.0, end=26408000.0, pd='ook-1', row='Man 1111', text='E'), Ann(star… |
| `ook_oregon` | tx | **masked** | caught | 43168 + 122 | 43168 + 122 (188 entries) | sigrok's annotations are the same on both copies | pass  |
| `pan1321` | tx | **caught** | silent | 19732 + 104 | 19732 + 104 (87 entries) | uart-1 TX warnings: Frame error | fail warnings: [Ann(start=1739792.0, end=1748473.0, pd='uart-1', row='TX warnings', text='Frame error'), Ann(… |
| `pca9571` | - | **n/a** | n/a | - | - | SDA is open drain and the master pulls it (rule 2) |  |
| `pjdl` | pjdl | **silent** | silent | 10206 + 176 | 10206 + 176 (19 entries) | decoded differently, no error annotation: [('pjdl-1', 'Frames', 'INIT 50 4a 4c 4c 00 ff')] | fail ["frames: sent ['INIT 50 4a 44 4c 00 ff'], sigrok read ['INIT 50 4a 4c 4c 00 ff']", 'data bytes: sent 50… |
| `pjon` | line | **silent** | caught | 38034 + 352 | 38034 + 352 (49 entries) | decoded differently, no error annotation: [('pjdl-1', 'Frames', 'INIT 2a 32 0d 61 01 1f'), ('pjon-1', 'Relations', 'RX 42 - TX 1')] | fail frame 0: pjon read ['RX_ID 42', 'CFG - - crc32 svc_id - - tx_info -', 'LENGTH 13 (PAYLOAD 2)', 'META_CRC… |
| `qi` | qi | **silent** | caught | 12768 + 250 | 12768 + 250 (47 entries) | decoded differently, no error annotation: [('qi-1', 'Packets', 'Control Error: -10'), ('qi-1', 'Bytes', '03')] | fail packet at 0.268 ms: the line stays high after it (modulator left on) / packet at 0.268 ms: 43 edges that… |
| `rc_encode` | dout | **silent** | silent | 20558 + 80 | 20558 + 80 (102 entries) | decoded differently, no error annotation: [('rc_encode-1', 'Bits', 'U'), ('rc_encode-1', 'Bits', 'U')] | fail frame 0 word 1 sync low at cycle 18078 lasts 2800 cycles = 140.00 alpha, should be 124 alpha (+-75 cycle… |
| `rfm12` | sdi | **n/a** | silent | 13232 + 10 | - | the clean copy does not pass the judge: fail ['cycle 200: SDI changed 0.0 ns before SCK rose (tDS 5 ns)', 'cycle 210: SDI changed 0.0 ns before SCK r… |  |
| `rgb_led_spi` | mosi | **silent** | silent | 54346 + 592 | 54346 + 592 (20 entries) | decoded differently, no error annotation: [('rgb_led_spi-1', 'rgb', '#ff0000')] | fail sent ['#4b6579', '#ff0080', '#017ec3'], sigrok read ['#4b6579', '#ff0000', '#017ec3'] |
| `rtc8564` | - | **n/a** | n/a | - | - | SDA is open drain and the master pulls it (rule 2) |  |
| `sae_j1850_vpw` | data | **caught** | caught | 11246 + 256 | 11246 + 256 (32 entries) | sae_j1850_vpw-1 Warnings: Short data phase | fail ['active symbol at 2683.5 us is 256.0 us (64 or 128 +- 3, K42.1)'] |
| `sbus_futaba` | sbus | **caught** | caught (seen) | 15514 + 100 | 15514 + 100 (46 entries) | sbus_futaba-1 Warnings: Invalid data | fail warning/error annotations: [(1461400.0, 'Warnings', 'Invalid data'), (1551400.0, 'RX warnings', 'Frame e… |
| `sda2506` | d | **silent** | silent | 44884 + 34 | 44884 + 34 (29 entries) | decoded differently, no error annotation: [('sda2506-1', 'Data', 'data: B0'), ('sda2506-1', 'Commands', 'Write to 35: B0')] | fail sigrok read / [('E', 75), ('W', 75, 101), ('E', 53), ('W', 53, 176)] / sent / [('E', 75), ('W', 75, 101)… |
| `sdcard_sd` | cmd | **silent** | caught | 39942 + 238 | 39942 + 238 (27 entries) | decoded differently, no error annotation: [('sdcard_sd-1', 'Fields', 'Argument: 0x72007f5a')] | fail ['token 1 bits: sigrok read 010000000111001000000000011111110101101011011101, sent 010000000111001000000… |
| `sdcard_spi` | mosi | **silent** | silent | 22744 + 96 | 22744 + 96 (45 entries) | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', '58 00 00 00 00 43 FF FF FF FE 4B 65 79 A5 57 96 FF FF FF FF FF FF FF'), ('sdc… | fail ["cmds[1]: sigrok read ('CMD24', 0, 33), sent ('CMD24', 512, 33)"] (decoder rows {('spi-1', 'MISO transf… |
| `sdq` | sdq | **masked** | silent | 22556 + 60 | 22556 + 60 (48 entries) | sigrok's annotations are the same on both copies | pass  |
| `seven_segment` | a | **silent** | silent | 15474 + 58 | 15474 + 58 (13 entries) | decoded differently, no error annotation: [('seven_segment-1', 'Decoded digits', 'i'), ('seven_segment-1', 'Decoded digits', 'b')] | fail sent 08080001020304050607090a0b0c0d0e / sigrok read  '8 8 0 1 2 3 4 5 ib6 7 9 - E H L p' / wanted       … |
| `sipi` | txp | **caught** | caught | 1462 + 12 | 1462 + 12 (31 entries) | sipi-1 Warnings: CRC mismatch | fail warning annotations: [('sipi-1', 'CRC mismatch')] |
| `sle44xx` | - | **n/a** | n/a | - | - | I/O is open drain and the reader pulls it (rule 2) |  |
| `spdif` | spdif | **silent** | silent (seen) | 12218 + 10 | 12218 + 10 (190 entries) | decoded differently, no error annotation: [('spdif-1', 'Info', 'S: 1')] | fail ['no transition at the start of time slot 29 at cycle 12218', 'sent 4b65/7965 7200/ffff 0001/8000, the l… |
| `spi_master` | mosi | **silent** | silent | 628 + 30 | 628 + 30 (8 entries) | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', '9A 5C 11 E7'), ('spi-1', 'MOSI data', '11')] | fail sent ['9A', '5C', '31', 'E7'], sigrok read ['9A', '5C', '11', 'E7'] |
| `spiflash` | mosi | **silent** | silent | 4970 + 60 | 4970 + 60 (31 entries) | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', '02 01 23 40 4B 65 79 65 70 21'), ('spiflash-1', 'Commands', 'Page program (ad… | fail item 1: wanted PP 0x012340 4b6579657221, got PP 0x012340 4b6579657021 |
| `ssi32` | mosi | **silent** | silent | 43792 + 78 | 43792 + 78 (14 entries) | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', '69 00 00 00'), ('spi-1', 'MOSI data', '69')] | fail TX row: sent ['> CTRL:0x29, LUN:0x5d, SIZE:0x08, CRC:0x98, DATA:0xe90ce983dad5ff0d', '> ACK:0xe9'], sigr… |
| `st25r39xx_spi` | mosi | **silent** | silent | 14726 + 240 | 14726 + 240 (33 entries) | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', '80 A5 DA'), ('st25r39xx_spi-1', 'Data', 'FIFOW: A5 DA')] | fail decoder read [('Write', 1, b'\x80'), ('Read', 63, b'\xea'), ('Cmd', 'CLRFIFO', b''), ('FIFOW', None, b'\… |
| `st7735` | mosi | **silent** | silent | 16426 + 480 | 16426 + 480 (16 entries) | decoded differently, no error annotation: [('st7735-1', 'Fields', '01')] | fail sent C2A D00 D02 D00 D81 C2C DF8 D00, sigrok read C2A D00 D02 D00 D01 C2C DF8 D00 |
| `stepper_motor` | step | **silent** | silent | 12742 + 120 | 12742 + 120 (13 entries) | decoded differently, no error annotation: [('stepper_motor-1', 'Speeds', '16667 steps/s')] | fail 9 rising STEP edges for 10 steps |
| `swd` | swdio | **silent** | silent | 1512 + 60 | 1512 + 60 (17 entries) | decoded differently, no error annotation: [('swd-1', 'data', '0x2ba00477'), ('swd-1', 'parity', '10')] | fail [('read', 'IDCODE'), ('ack', 'OK'), ('data', '0x2ba00477'), ('parity', '10')] |
| `swim` | - | **n/a** | n/a | - | - | SWIM is open drain and the device pulls it (rule 2) |  |
| `t55xx` | data | **masked** | silent | 45356 + 32 | 45356 + 32 (190 entries) | sigrok's annotations are the same on both copies | pass  |
| `tca6408a` | - | **n/a** | n/a | - | - | SDA is open drain and the expander pulls it (rule 2) |  |
| `tdm_audio` | data | **silent** | silent | 30904 + 468 | 30904 + 468 (46 entries) | decoded differently, no error annotation: [('tdm_audio-1', 'Ch1', 'Channel 1: 0d20')] | fail the judge's receiver: data frames read [4b65,7965,7220,5444] [0d20,6175,6469,6f21]; sent [4b65,7965,7220… |
| `tlc5620` | data | **silent** | silent | 17338 + 480 | 17338 + 480 (19 entries) | decoded differently, no error annotation: [('tlc5620-1', 'Voltage updates', 'Updating voltages: DACA=0.00V DACB=6.57V DACC=1.17V DACD=4.25V'), ('tlc5… | fail row Fields: 15 annotations, 15 expected; first difference at 8: read 'DAC value: 91', expected 'DAC valu… |
| `uart` | tx | **silent** | silent (seen) | 18304 + 520 | 18304 + 520 (23 entries) | decoded differently, no error annotation: [('uart-1', 'RX data', '64')] | fail sent 4b6579657200ff, sigrok read 4b6579647200ff |
| `usb_hid_keyboard` | dp + dm | **caught** | caught | 51962 + 40 | 51962 + 40 (190 entries) | usb_packet-1 Packet fields: CRC16 ERROR: 0xFDDA | fail [(856050, 'CRC16 ERROR: 0xFDDA'), (866721, 'Bit stuff error')] |
| `usb_ls_device` | dp + dm | **caught** | caught | 11566 + 40 | 11566 + 40 (162 entries) | usb_packet-1 Packets: UNKNOWN | pass  |
| `usb_packet` | dp + dm | **caught** | caught (seen) | 18002 + 40 | 18002 + 40 (125 entries) | usb_packet-1 Packet fields: SYNC ERROR: 00000110 | fail ["the function's packet at cycle 18082 (None): starts 168.00 bit times after the host's EOP", "the funct… |
| `usb_power_delivery` | cc | **caught** | caught | 35608 + 100 | 35608 + 100 (190 entries) | usb_power_delivery-1 Warnings: Bad CRC f1b07629 != c3b07629 | fail ['Bad CRC f1b07629 != c3b07629', 'No EOP'] |
| `usb_request` | dp + dm | **caught** | caught | 18226 + 40 | 18226 + 40 (190 entries) | usb_packet-1 Packet fields: CRC16 ERROR: 0xE9AF | fail [Ann(start=346425.0, end=357107.0, pd='usb_packet-1', row='Packet fields', text='CRC16 ERROR: 0xE9AF')] |
| `wiegand` | d1 | **silent** | silent (seen) | 49828 + 200 | 49828 + 200 (8 entries) | decoded differently, no error annotation: [('wiegand-1', 'Stream states', '4 bits 0110')] | fail the panel model read [Frame(4 bits 0110)], sent 01101 |
| `ws2812` | din | **silent** | silent | 5484 + 24 | 5484 + 24 (53 entries) | decoded differently, no error annotation: [('rgb_led_ws281x-1', 'RGB components', '01'), ('rgb_led_ws281x-1', 'RGB values', '#3e01a7')] | fail sent ['#c4125a', '#3e81a7'], sigrok read ['#c4125a', '#3e01a7'] |
| `x2444m` | di | **silent** | silent (seen) | 6836 + 240 | 6836 + 240 (15 entries) | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', 'CB E0 DE'), ('x2444m-1', 'write', 'WRITE: 0x9 => 0xe0de')] | fail first difference at instruction 2: sent 'WRITE: 0x9 => 0xc0de', sigrok read 'WRITE: 0x9 => 0xe0de' |
| `xfp` | - | **n/a** | n/a | - | - | SDA is open drain and the host pulls it (rule 2) |  |
| `xy2_100` | x | **caught** | caught | 4450 + 30 | 4450 + 30 (87 entries) | xy2-100-1 Warnings: Parity error | fail ['x: Parity error', 'x: parity NOK'] |

### 6.4 Rule 3b, after the results: the masked rows one change later

Not part of the pre-registration (section 7, 02:50 UTC): for each masked
row the flip moved to the next change of the line, then the next, up to
8, until the outcome was not masked (`tools/faults.py --sweep`).

| Protocol | Places later | Outcome | Flip (cycle + width) | What sigrok showed |
|---|---|---|---|---|
| `adns5020` | 1 | silent | 10176 + 240 | decoded differently, no error annotation: [('spi-1', 'MOSI transfers', 'CD 01'), ('adns5020-1', 'Writes', 'Reserved 0x4d: 0x1')] |
| `em4305` | 1 | masked | 67018 + 24 | sigrok's annotations are the same on both copies |
| `em4305` | 2 | masked | 67042 + 24 | sigrok's annotations are the same on both copies |
| `em4305` | 3 | masked | 67066 + 24 | sigrok's annotations are the same on both copies |
| `em4305` | 4 | masked | 67090 + 24 | sigrok's annotations are the same on both copies |
| `em4305` | 5 | masked | 67114 + 24 | sigrok's annotations are the same on both copies |
| `em4305` | 6 | masked | 67138 + 24 | sigrok's annotations are the same on both copies |
| `em4305` | 7 | masked | 67162 + 24 | sigrok's annotations are the same on both copies |
| `em4305` | 8 | masked | 67186 + 24 | sigrok's annotations are the same on both copies |
| `ir_nec` | 1 | caught | 34104 + 8 | ir_nec-1 Warnings: Address# error: 0x5659 |
| `microwire` | 1 | silent | 17298 + 240 | decoded differently, no error annotation: [] |
| `nes_gamepad` | 1 | silent | 19328 + 720 | decoded differently, no error annotation: [('nes_gamepad-1', 'Button states', 'East'), ('spi-1', 'MISO data', 'FE')] |
| `ook_oregon` | 1 | masked | 43412 + 122 | sigrok's annotations are the same on both copies |
| `ook_oregon` | 2 | masked | 43656 + 122 | sigrok's annotations are the same on both copies |
| `ook_oregon` | 3 | masked | 43900 + 122 | sigrok's annotations are the same on both copies |
| `ook_oregon` | 4 | masked | 44144 + 122 | sigrok's annotations are the same on both copies |
| `ook_oregon` | 5 | caught | 44388 + 122 | ook-1 Info: Not Manchester encoded or wrong preamble |
| `sdq` | 1 | silent | 22806 + 60 | decoded differently, no error annotation: [('sdq-1', 'Bytes', 'Byte: 0x39'), ('sdq-1', 'Bytes', 'Byte: 0x80')] |
| `t55xx` | 1 | masked | 45388 + 32 | sigrok's annotations are the same on both copies |
| `t55xx` | 2 | masked | 45420 + 32 | sigrok's annotations are the same on both copies |
| `t55xx` | 3 | masked | 45452 + 32 | sigrok's annotations are the same on both copies |
| `t55xx` | 4 | masked | 45484 + 32 | sigrok's annotations are the same on both copies |
| `t55xx` | 5 | masked | 45516 + 32 | sigrok's annotations are the same on both copies |
| `t55xx` | 6 | masked | 45548 + 32 | sigrok's annotations are the same on both copies |
| `t55xx` | 7 | masked | 45580 + 32 | sigrok's annotations are the same on both copies |
| `t55xx` | 8 | masked | 45612 + 32 | sigrok's annotations are the same on both copies |
| `jtag_stm32` | 1 | silent | 15762 + 180 | decoded differently, no error annotation: [('jtag-1', 'Bitstrings (TDI)', 'DR TDI: 10100100 (0xa4), 8 bits'), ('jtag_stm32-1', 'Items', 'BYPASS: 10100100')] |

### 6.5 Rows added after the first run

Tier 2 T42 to T45, predicted and pushed (6d833e3) before they ran
(2026-12-18 03:02 UTC): all four as predicted. `edid` n/a (rule 2);
`nrf905`, `ssi32` and `arm_itm` silent. In `arm_itm` the flip turned a
stimulus packet's header into a DWT watchpoint header: the decoder shows
"Watchpoint 0: Read data 0xef" in place of the text and the value, with
no warning.

| Order | Row | Registered | Run | Prediction | Result |
|---|---|---|---|---|---|
| T42 | `edid` | 6d833e3, 03:01 | 03:02 | n/a | n/a |
| T43 | `nrf905` | 6d833e3, 03:01 | 03:02 | silent | silent |
| T44 | `ssi32` | 6d833e3, 03:01 | 03:02 | silent | silent |
| T45 | `arm_itm` | 6d833e3, 03:01 | 03:02 | silent | silent |
| T46 | `eeprom24xx` | 3722f41, 03:23 | 03:24 | n/a | n/a |
| T47 | `rgb_led_spi` | 7ed289c, 03:11 | 03:11 | silent | silent (one colour byte changed: #ff0080 read as #ff0000) |
| before | `spi_master` | be81fdf (section 5); case 485a8be, 03:28 | 03:29 | silent | silent (one MOSI byte changed: 31 read as 11) |
| before | `ws2812` | be81fdf (section 5); case 485a8be, 03:28 | 03:29 | silent | silent (one colour changed: #3e81a7 read as #3e01a7) |
| before | `jtag_master` | be81fdf (section 5); case 485a8be, 03:28 | 03:29 | silent | silent (one DR bit changed) |
| T48 | `jtag_stm32` | fdeaf56, 03:35 | 03:35 | silent | masked (no scan sampled the flipped span: the annotations are the same; one change later, silent: a BYPASS bit read as 0) |
| T49 | `ltc26x7` | 55f9d4e, 03:41 | 03:42 | n/a | n/a (rule 2) |
| T50 | `spiflash` | 41d2392, 03:59 | 04:00 | silent | silent (one PP data byte changed: 72 read as 70, no warning) |
| T51 | `usb_request` | e9673e1, 04:08 | 04:08 | caught | caught (CRC16 ERROR) |
| T52 | `adxl345` | 4978032, 04:18 | 04:18 | silent | silent (DATAX1 65h read as 64h: X 0x644B, no warning) |
| T53 | `ltc242x` | 4673393, 04:35 | 04:35 | silent | silent (CH0 1.118760V read as 1.115830V) |
| T54 | `ds2408` | 46e371f, 04:44 | 04:44 | n/a | n/a (rule 2) |
| T55 | `pan1321` | 083183c, 04:57 | 04:57 | silent | **caught**, not as predicted: the chosen change was the start bit of the 14th character, so the receiver missed that frame and resynchronised on a data edge (`uart` Frame error twice) |
| T56 | `ds1307` | 19bc30e, 05:05 | 05:05 | n/a | n/a (rule 2) |
| T57 | `arm_etmv3` | d5f262d, 05:19 | 05:19 | caught | caught (uart Frame error: the stop bit of the first branch byte) |
| T58 | `eeprom93xx` | 48fce2d, 2026-12-21 20:56 | 20:57 | silent | silent (the second word's last bit: 0x7965 read as 0x7964, no warning) |
| T59 | `mlx90614` | 17f018d, 2026-12-21 20:59 | 20:59 | silent | silent (low byte D2h read as F2h: 301.16 K shown as 301.80 K, no warning; the PEC is not checked) |
| T60 | `amulet_ascii` | a823830, 2026-12-21 21:26 | 21:27 | silent | silent (the start bit of 'H': read as A4h, `Value: ¤i`, no warning) |
| before | `swd` | be81fdf (section 5, caught); case and silent 3674a40, 04:26 | 04:26 | silent | silent (DPIDR bit 12 flipped: 0x2ba00477, `parity` 10, no error row) |
| before | `usb_ls_device` | be81fdf (section 5); case 4f67b95, 04:28 | 04:28 | caught | caught (usb_packet `Packets: UNKNOWN`) |
| before | `can` | be81fdf (section 5) | not run | caught | n/a: rule 2, a receiver pulls the open-drain bus low in every ACK slot (section 5) |
| before | `i2c_master` | be81fdf (section 5) | not run | n/a | n/a: rule 2, the target pulls SDA (section 5) |
| before | `ps2_host` | be81fdf (section 5) | not run | n/a | n/a: rule 2, the device drives both lines (section 5) |
| before | `eth_10bt_tx` | be81fdf (section 5) | not run | n/a | n/a: rule 4, 50 ns half-bits are 3 cycles at 60 MHz (section 5) |

### 6.6 The RTL

`test/test_faults.py` replays a row's fault run into the three-tile RTL
(`make NCORES=3`): the model's inputs of every cycle from reset, the
RTL's pads compared with the model's in every cycle, the capture's
read-out included. A row that matches puts the same wire in front of
sigrok and the same capture in front of the check, so the model's
outcome is the RTL's. First run, 2026-12-18: `wiegand`, 101,837 cycles,
every pad equal. The nightly job (`.github/workflows/faults.yaml`) runs
every row; `tools/test_faults.py` checks every row's outcome on the
model on each push that touches the harness or a judge.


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
- **2026-12-18 02:40 UTC, after the first full run: two harness faults
  fixed.** (1) A judge's line model that writes `rig.m.ext_uio` itself
  (the USB host of `usb_hid_keyboard`, among others) wrote tile 0's copy,
  which `KeyerN.step` overwrites every cycle, so the host never reached
  the device and the row read "the line changes 0 times". `rig.m` is now
  a view of the chip's pads and external levels (`faults.ChipView`). (2)
  Two judges (`nrf24l01`, `swim`) run sigrok through their own `sigrok()`
  function (FB-010's unescaped JSON trace), which the call-by-call pairing
  did not hook, so `nrf24l01` read "the check runs no sigrok decoder".
  Both entry points are hooked now. The 25 rows whose judges use `rig.m`
  or their own `sigrok()` ran again: only `nrf24l01` (now caught) and
  `usb_hid_keyboard` (now caught) changed. The rule, the thresholds, the
  lines and the predictions did not change.
- **2026-12-18 02:50 UTC: rule 3b, after the results.** The masked rows
  were run again with the flip moved to the next changes of the line
  (6.4). This is reported beside rule 3's outcomes, not instead of them:
  sections 6.1 to 6.3 are rule 3's.
- **2026-12-18 03:00 UTC: the RTL replay.** `FaultRig(io_log=True)`
  records each cycle's inputs and pads for `test/test_faults.py`; it
  changes nothing the model does.
- **Upstream candidate (F-011 d):** `pjon`, a frame cut short (the flip
  ends the link-layer frame after 6 bytes) is annotated as a frame with
  LENGTH 13 and no warning. To be reproduced with a minimal capture on
  the pinned decoder before a draft goes in `docs/upstream/`.
- **2026-12-18 03:01 UTC: rows added for tier 2 T42 to T45** (`edid`,
  `nrf905`, `ssi32`, `arm_itm`) with their predictions, committed and
  pushed before they ran. Their results go in 6.3 and 6.5; 6.1 counts
  the first 76 only. Later rows are added the same way, one commit per
  protocol before its run (the commit's time is the registration time).
