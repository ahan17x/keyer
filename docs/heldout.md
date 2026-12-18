# Held-out protocol test (pre-registered)

Pre-registered on 2026-12-16 by Claude Code session 11 (DECISIONS D-071), before the draw.
The commit that adds this file, pushed to GitHub before Ahan rolls, is its timestamp.
Nothing below changes after that commit except the results section.

## 1. The pool

**Source.** sigrok's protocol decoders at libsigrokdecode commit
`71f451443029322d57376214c330b518efd84f88` (master, 2024-10-01), the commit CI
decodes against (`scripts/sigrok_decoders.sh`). It has 131 decoders: 68 read
logic lines directly (`inputs = ['logic']`), 63 stack on another decoder.

**Rule.** A decoder is in the pool when all of these hold:

1. It reads logic lines directly (a wire protocol). Stacked decoders are
   out: they are a layer above a wire protocol (list in section 1.3).
2. Digital only, and at most 8 pins for a working link.
3. A rate the protocol allows is one Keyer's firmware can reach at 60 MHz
   (the timing check, `keyerasm --check-timing`).
4. Not already in `fw/`.
5. It is a protocol: decoders that measure any signal (counters, timing,
   bit-rate guessers) are out, since there is nothing to implement.
6. sigrok can run it in CI.

Rates in the table are the target, from the decoder's options or from
memory, and are not verified facts. When a protocol is drawn, its rate
and timing are checked against a fetched primary source (a FACTS row)
before work starts. A protocol whose standard rate then proves
unreachable is reported as a fail, "does not fit", like any other fail.

### 1.1 The pool: 45 decoders, numbered in alphabetical order of decoder id

| No. | Decoder id | Name | Pins (required; optional) | Target rate or timing |
|---|---|---|---|---|
| 1 | `am230x` | Aosong AM230x/DHTxx/RHTxx | sda | single-wire sensor bus, bits of 26 to 70 us |
| 2 | `aud` | Advanced User Debugger | audck, naudsync, audata3, audata2, audata1, audata0 | clocked by the driving side; any slow AUD clock |
| 3 | `avr_pdi` | Atmel Program and Debug Interface | reset, data | clocked, up to 10 MHz; any slower clock |
| 4 | `caliper` | Digital calipers | clk, data | clocked, a few kHz |
| 5 | `cec` | HDMI-CEC | cec | about 400 bit/s, 2.4 ms bits, open drain |
| 6 | `cjtag` | Compact Joint Test Action Group (IEEE 1149.7) | tckc, tmsc | clocked by the probe; any slow TCKC |
| 7 | `dali` | Digital Addressable Lighting Interface | dali | 1200 bit/s Manchester |
| 8 | `dcf77` | DCF77 time protocol | data | one bit a second, 100 or 200 ms pulses |
| 9 | `dsi` | Digital Serial Interface | dsi | 1200 bit/s Manchester |
| 10 | `em4100` | RFID EM4100 | data | RF/64 at 125 kHz: about 2 kbit/s Manchester (demodulated line) |
| 11 | `em4305` | RFID EM4205/EM4305 | data | RF/32 or RF/64 at 125 kHz (demodulated line) |
| 12 | `flexray` | FlexRay | channel | 2.5 Mbit/s (24 cycles a bit; 5 and 10 Mbit/s likely do not fit) |
| 13 | `graycode` | Gray code and rotary encoder | ; ? | quadrature / Gray code from a rotary encoder, any rate |
| 14 | `i2s` | Integrated Interchip Sound | sck, ws, sd | clocked; e.g. 8 kHz x 32 bits = 256 kHz SCK |
| 15 | `ir_nec` | IR NEC | ir | NEC IR frame, 562.5 us units (demodulated line) |
| 16 | `ir_rc5` | IR RC-5 | ir | RC-5, 889 us half bits (demodulated line) |
| 17 | `ir_rc6` | IR RC-6 | ir | RC-6, 444 us units (demodulated line) |
| 18 | `ir_sirc` | Sony IR (SIRC) | ir | Sony SIRC, 600 us units (demodulated line) |
| 19 | `lfast` | NXP LFAST interface | data | the decoder's default 10 Mbit/s: 6 cycles a bit, serializer territory; doubtful |
| 20 | `maple_bus` | SEGA Maple bus | sdcka, sdckb | about 2 Mbit/s, edges 250 ns apart (15 cycles); doubtful |
| 21 | `mdio` | Management Data Input/Output | mdc, mdio | clocked, up to 2.5 MHz MDC |
| 22 | `microwire` | Microwire | cs, sk, si, so | clocked, up to a few MHz |
| 23 | `miller` | Miller encoding | data | Miller (delay) code, any rate the decoder's option names |
| 24 | `morse` | Morse code | data | Morse code timing, any WPM |
| 25 | `onewire_link` | 1-Wire serial communication bus (link layer) | owr | 1-Wire standard speed: 60 us slots, 480 us reset |
| 26 | `ook` | On-off keying | data | on-off keyed data (Manchester or differential Manchester), kHz rates |
| 27 | `pjdl` | Padded Jittering Data Link | data | PJDL mode 1 to 4, tens of kbit/s |
| 28 | `qi` | Qi charger protocol | qi | Qi packets, 2 kbit/s biphase |
| 29 | `rc_encode` | Remote control encoder | data | PT2262-style remote encoder, ms timing |
| 30 | `sae_j1850_vpw` | SAE J1850 VPW. | data | 10.4 kbit/s variable pulse width |
| 31 | `sda2506` | Siemens SDA 2506-5 | clk, d, ce | clocked EEPROM, slow |
| 32 | `sdcard_sd` | Secure Digital card (SD mode) | cmd, clk; dat0, dat1, dat2, dat3 | SD bus mode; 400 kHz identification clock and below |
| 33 | `sdq` | Texas Instruments SDQ | sdq | TI SDQ single wire, us timing |
| 34 | `seven_segment` | 7-segment display | a, b, c, d, e, f, g; dp | static levels on 7 or 8 segment lines |
| 35 | `sle44xx` | SLE44xx memory card | rst, clk, io | clocked memory card, slow |
| 36 | `spdif` | Sony/Philips Digital Interface Format | data | 32 kHz audio: 4.096 M cells/s, 14.6 cycles a cell (not an integer); doubtful |
| 37 | `st7735` | Sitronix ST7735 | cs, clk, mosi, dc | SPI-like display bus with D/C, up to 15 MHz; any slower clock |
| 38 | `stepper_motor` | Stepper motor position / speed | step, dir | step and direction pulses, any rate |
| 39 | `swim` | STM8 SWIM bus | swim | STM8 SWIM low speed: 2.75 us bits |
| 40 | `t55xx` | RFID T55xx | data | RF/32 to RF/128 at 125 kHz (demodulated line) |
| 41 | `tdm_audio` | Time division multiplex audio | clock, frame, data | clocked; any slow bit clock |
| 42 | `tlc5620` | Texas Instruments TLC5620 | clk, data; load, ldac | clocked DAC load, up to 1 MHz |
| 43 | `usb_power_delivery` | USB Power Delivery | cc1; cc2 | BMC on CC, 300 kbit/s (200 cycles a bit) |
| 44 | `wiegand` | Wiegand interface | d0, d1 | 50 us pulses, ms apart |
| 45 | `xy2-100` | XY2-100(E) and XY-200(E) galvanometer protocol | clk, sync, data; status | 2 MHz clock, 20-bit frames (30 cycles a clock period) |

### 1.2 Excluded wire-level decoders (23), with the reason

| Decoder id | Reason |
|---|---|
| `can` | already in fw/ (fw/can.s) |
| `i2c` | already in fw/ (i2c_master.s, i2c_slave.s) |
| `jtag` | already in fw/ (jtag_master.s) |
| `ps2` | already in fw/ (ps2_host.s) |
| `rgb_led_ws281x` | already in fw/ (ws2812.s) |
| `spi` | already in fw/ (spi_master.s, spi_slave.s) |
| `swd` | already in fw/ (swd.s) |
| `uart` | already in fw/ (uart.s) |
| `usb_signalling` | already in fw/ (usb_ls_device.s) |
| `ieee488` | more than 8 pins: 8 data lines plus handshake and management lines |
| `mcs48` | more than 8 pins: a CPU bus (data, address, control) |
| `z80` | more than 8 pins: a CPU bus (data, address, control) |
| `ac97` | bit rate: a fixed 12.288 MHz bit clock (under 5 cycles a bit at 60 MHz) |
| `lpc` | bit rate: the fixed 33 MHz LPC clock, above the 60 MHz core's reach |
| `ir_irmp` | cannot run in CI: needs the native IRMP library (ctypes), which CI's packaged libsigrokdecode 0.5.3 does not have |
| `counter` | not a protocol: counts edges of any signal (a measurement utility) |
| `guess_bitrate` | not a protocol: measures any signal |
| `jitter` | not a protocol: measures any signal |
| `numbers_and_state` | not a protocol: reads any group of lines as numbers |
| `parallel` | not a protocol: samples any parallel bus on a clock |
| `pwm` | not a protocol: measures the duty cycle of any signal |
| `signature` | not a protocol: a signature-analysis checksum of any line |
| `timing` | not a protocol: measures any signal |

### 1.3 Stacked decoders (63), excluded by rule 1

Each stacks on the decoder after the arrow: `ad5626` < spi; `ad79x0` < spi; `ade77xx` < spi; `adf435x` < spi; `adns5020` < spi; `adxl345` < spi; `amulet_ascii` < uart; `arm_etmv3` < uart; `arm_itm` < uart; `arm_tpiu` < uart; `atsha204a` < i2c; `avr_isp` < spi; `cc1101` < spi; `cfp` < mdio; `dmx512` < uart; `ds1307` < i2c; `ds2408` < onewire_network; `ds243x` < onewire_network; `ds28ea00` < onewire_network; `edid` < i2c; `eeprom24xx` < i2c; `eeprom93xx` < microwire; `enc28j60` < spi; `hdcp` < i2c; `i2cdemux` < i2c; `i2cfilter` < i2c; `jtag_ejtag` < jtag; `jtag_stm32` < jtag; `lin` < uart; `lm75` < i2c; `ltc242x` < spi; `ltc26x7` < i2c; `max72xx` < spi; `mcp230xx` < i2c; `midi` < uart; `mlx90614` < i2c; `modbus` < uart; `mrf24j40` < spi; `mxc6225xu` < i2c; `nes_gamepad` < spi; `nrf24l01` < spi; `nrf905` < spi; `nunchuk` < i2c; `onewire_network` < onewire_link; `ook_oregon` < ook; `ook_vis` < ook; `pan1321` < uart; `pca9571` < i2c; `pjon` < pjon_link; `rfm12` < spi; `rgb_led_spi` < spi; `rtc8564` < i2c; `sbus_futaba` < uart; `sdcard_spi` < spi; `sipi` < lfast; `spiflash` < spi; `ssi32` < spi; `st25r39xx_spi` < spi; `tca6408a` < i2c; `usb_packet` < usb_signalling; `usb_request` < usb_packet; `x2444m` < spi; `xfp` < i2c.

## 2. The draw

Ahan rolls one ordinary six-sided die on camera, in one take, without
stopping the recording between rolls. Each pool number takes three rolls,
in order: a, b, c (each 1 to 6).

1. v = 36 (a - 1) + 6 (b - 1) + (c - 1), a number from 0 to 215, each
   equally likely.
2. If v is 180 or more, the three rolls are discarded and three new
   rolls are made (180 = 4 x 45 keeps every pool number equally likely).
3. Otherwise the pool number is (v mod 45) + 1.
4. If that number was already drawn, the three rolls are discarded and
   three new rolls are made.
5. Stop when five different numbers are drawn. Their order is the order
   of work.

Example: rolls 3, 5, 2 give v = 72 + 24 + 1 = 97, pool number 97 mod 45 + 1 = 8.

Ahan sends the rolls as well as the five numbers; the session
recomputes the numbers from the rolls and logs both.

## 3. The rules for each drawn protocol

1. Firmware in `fw/`, assembled at 60 MHz and 50 MHz with
   `--check-timing` 0 faults.
2. A protocol model in `tools/` written from the standard, by a subagent
   that does not read the firmware.
3. A test at 60 MHz in which sigrok's decoder (the commit above) decodes
   the firmware's signal, with the firmware run against the model.
4. At least one RTL cocotb run.
5. An FPGA run decoded by the AD3 (BENCH).
6. Every result is reported here, pass or fail, with the hardware tag it
   ran on (`rtl-freeze`, `keyer-s0`, ...). "Does not fit" (program
   memory, pins, timing) is a valid fail. Nothing is dropped quietly.
7. After the draw the five come first, one commit each, with the draw
   time and each pass time logged in section 4 and in WORKLOG.

## 4. Results

Draw: section 2's dice draw was never made and is replaced by `docs/catalogue.md`
(F-001 in `docs/FACTORY_LOG.md`, 2026-12-16): drand quicknet round 34880212, published and fetched 2026-12-16 18:00:06 UTC. The order
is in catalogue.md section 5; the first five are `ir_rc6`, `flexray`, `sle44xx`, `tdm_audio`, `wiegand`.

| Order | Pool no. | Decoder | Firmware | Model | sigrok test | RTL cocotb | FPGA + AD3 | Tag | Result | Time |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 17 | `ir_rc6` | fw/ir_rc6.s | tools/protomodels_ir_rc6.py (receiver) | pass, 14 of 14, 60 and 50 MHz | pass (10.8 MHz, 356,400 cycles) | pending (BENCH 7.1 wiring) | keyer-s2 RTL; ISS as keyer-s0 | pass (simulation, RTL); FPGA pending | draw 18:00; judged 18:26; RTL 18:53 (2026-12-16 UTC) |
| 2 | 12 | `flexray` | fw/flexray.s | tools/protomodels_flexray.py (receiver) | pass, 12 of 12, 60 and 50 MHz | pass (60 MHz) | pending: 400 ns bits need the AD3's buffer, not Record mode (BENCH 7.4) | keyer-s2 RTL; ISS as keyer-s0 | pass (simulation, RTL); FPGA pending | draw 18:00; judged 18:18; RTL 18:50 (2026-12-16 UTC) |
| 3 | 35 | `sle44xx` | fw/sle44xx.s | tools/protomodels_sle44xx.py (the reader) | pass, 10 of 10, 60 and 50 MHz | pass (60 MHz, reader model on the pins) | pending: the bench needs the reader's side on RST, CLK and I/O (BENCH 7.3) | keyer-s2 RTL; ISS as keyer-s0 | pass (simulation, RTL); FPGA pending | draw 18:00; judged 18:43; RTL 18:51 (2026-12-16 UTC) |
| 4 | 41 | `tdm_audio` | fw/tdm_audio.s | tools/protomodels_tdm_audio.py (receiver) | pass, 14 of 14, 60 and 50 MHz | pass (60 MHz, FS_HZ 2000) | pending (BENCH 7.1 wiring; 128 kHz bit clock at 1 MS/s) | keyer-s2 RTL; ISS as keyer-s0 | pass (simulation, RTL); FPGA pending | draw 18:00; judged 18:51; RTL 18:53 (2026-12-16 UTC) |
| 5 | 44 | `wiegand` | fw/wiegand.s | tools/protomodels_wiegand.py (the panel) | pass, 9 of 9, 60 and 50 MHz | pass (5 MHz, 70,200 cycles) | pending (BENCH 7.1 wiring) | keyer-s2 RTL; ISS as keyer-s0 | pass (simulation, RTL); FPGA pending | draw 18:00; judged 19:12; RTL 19:13 (2026-12-16 UTC) |

Orders 6 to 45 were judged by the brief's rules (blind writer, hidden
sigrok judge, 60 and 50 MHz, an RTL run each; this section's model and
FPGA rules apply to the first five only). Their rows are in
`docs/PROTOCOLS.md`. **The pool: 45 of 45 pass in simulation and on the
RTL** (43 on the first blind hand-in; `ir_rc5` and `seven_segment` on the
second), finished 2026-12-17 03:17 UTC, on keyer-s2 RTL with the ISS as
keyer-s0. catalogue.md section 4 predicted 34. FPGA runs are pending for
all 45 (BENCH 7).
