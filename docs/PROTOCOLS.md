# Protocols: one row each

Every protocol firmware was written by a writer that could not see its
test, and judged by a test the writer never saw. Status: `pass`, `fail`
(with the reason), `writing`, `judging`, or blank (not started). "Judge"
is the hidden test (`tools/judges/`); "runs" is the number of simulator
processes the blind writer started; "hand-ins" counts the writer's
hand-ins; "tag" is the hardware the result holds on. Words are of 256,
at 60 / 50 MHz. "Reason" is set for a fail, one of `memory`, `rate`,
`crc`, `coding`, `pins`, `judge`, `other`: what stopped it, so the fails
can be counted by cause. "Clock" is the `CLK_HZ` the judge ran the
firmware at in simulation: 60 MHz, or lower for a very slow protocol
(a frame a minute would take hours to simulate at 60 MHz), whose wire
timing is still the real one. Every protocol also assembles at 60 and
50 MHz. How the writers and judges are kept apart, and the tally of
fails by cause, are in `docs/FACTORY.md`; the dated record is
`docs/FACTORY_LOG.md`.

## Before this catalogue (not counted in it)

| Protocol | Firmware | Judge | Tag |
|---|---|---|---|
| UART 8N1 | fw/uart.s | tools/judges/test_judge_uart.py (the reference judge) | keyer-s0 |
| SPI master, SPI slave | fw/spi_master.s, fw/spi_slave.s | tools/test_fw.py, test_fw_spi_slave.py | keyer-s0 |
| I2C controller, I2C target | fw/i2c_master.s, fw/i2c_slave.s | tools/test_fw.py, test_fw_i2c_slave.py | keyer-s0 |
| CAN 2.0A | fw/can.s | tools/test_fw_can.py | keyer-s0 |
| JTAG, SWD | fw/jtag_master.s, fw/swd.s | tools/test_fw_jtag_master.py, test_fw_swd.py | keyer-s0 |
| PS/2 host | fw/ps2_host.s | tools/test_fw_ps2_host.py | keyer-s0 |
| WS2812 | fw/ws2812.s | tools/test_fw_ws2812.py | keyer-s0 |
| USB low-speed device | fw/usb_ls_device.s | tools/test_fw_usb_ls_device.py | keyer-s0 |

Two of these were reworked on 2026-12-26 for the settings the brief's FAQ
names, I2C at 100 and 400 kHz and SPI modes 0 to 3 (FACTS C17;
FACTORY_LOG F-028). Each was written without sight of its judge:

| Program | What changed | Judge | Words | On the RTL | On the board |
|---|---|---|---|---|---|
| I2C controller, `fw/i2c_master.s` | `-D I2C_HZ=100000` (the default) or `400000`: one SCL period is the smallest even number of cycles not below CLK_HZ / I2C_HZ, so 400.0 kHz at 60 MHz and 396.8 kHz at 50 MHz (126 cycles), 100.0 kHz at both, never above the rate asked; the build is refused if a time would be under the mode's minimum. Before, 400 kHz asked gave about 300 kHz, and the default's SCL high was under Standard-mode's 4.0 us | tools/judges/test_fwjudge_i2c_master.py (68 tests; the file as it was fails 22 of the 32 it can run) | 117 (139 before) | test/test_i2c_master_rates.py: Fast-mode at 60 and 50 MHz, 2 of 2 | BENCH 8.14: an SSD1306 written at Fast-mode, 378.8 kHz measured (the model's 396.8 kHz and the pull-ups' rise), every byte ACKed |
| SPI target, `fw/spi_slave.s` | `-D SPI_MODE=0..3` (0 the default, and word for word the 55 words it was) | tools/judges/test_fwjudge_spi_slave.py (118 tests) | 91 | test/test_spi_slave_modes.py: 4 of 4 | BENCH 8.15: each mode played by the AD3 at 100 kHz, the bytes received and sent as the model's |

Limits, stated: the Fast-mode set-up time of a repeated START is checked
against INF-8077i's figure, not a quoted row of UM10204 (FACTS_PROTOCOLS
KI.9, unverified as UM10204's); a build with the old `-D I2C_Q=` keeps the
old timing with no check against the bus minimums. In the SPI target's
CPHA 1 modes, a master that raises CS_n inside a byte's eighth clock pulse
and returns SCK to idle exactly one core cycle later can have that
cut-short byte reported (about one alignment in four); the thread reads
one pin every second cycle, so firmware cannot tell the two cases apart
(KS.16). No source was fetched for mode 2's shifting edge (KS.5).
| 10BASE-T transmit | fw/eth_10bt_tx.s | tools/test_fw_eth_10bt_tx.py | keyer-s0 (60 MHz only) |

## Tier 1: the pool (heldout.md section 1.1), in the order of the draw

In the order of docs/catalogue.md section 5 (drand quicknet round
34880212, published 2026-12-16 18:00 UTC). The first five (1 to 5) also
follow heldout.md section 3 (a protocol model, an RTL run, an FPGA run).

| Order | No. | Decoder | Status | Reason | Judge | Clock | Words | Rate | Runs | Hand-ins | Tag |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 17 | `ir_rc6` | pass |  | tools/judges/test_judge_ir_rc6.py (14 tests) | 60 and 50 MHz; RTL 10.8 MHz | 62 / 62 | RC-6 mode 0, t = 444.44 us, 36 kHz carrier | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 2 | 12 | `flexray` | pass |  | tools/judges/test_judge_flexray.py (12 tests) | 60 and 50 MHz | 78 / 78 | 2.5 Mbit/s (24 / 20 cycles a bit) | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 3 | 35 | `sle44xx` | pass |  | tools/judges/test_judge_sle44xx.py (10 tests) | 60 and 50 MHz | 115 / 115 | reader clock 38 to 50 kHz; answer within 2.5 us | 6 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 4 | 41 | `tdm_audio` | pass |  | tools/judges/test_judge_tdm_audio.py (14 tests) | 60 and 50 MHz | 32 / 32 | 8 kHz x 4 slots x 16 bits, 512 kHz bit clock (bench and RTL: 2 kHz frames) | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 5 | 44 | `wiegand` | pass |  | tools/judges/test_judge_wiegand.py (9 tests) | 60 and 50 MHz; RTL 5 MHz | 58 / 58 | 40 us pulses, 2 ms apart, frames 10 ms apart | 17 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 6 | 21 | `mdio` | pass |  | tools/judges/test_judge_mdio.py (14 tests) | 60 and 50 MHz | 97 / 97 | MDC 2.5 MHz (RTL and bench case 250 kHz) | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 7 | 25 | `onewire_link` | pass |  | tools/judges/test_judge_onewire_link.py (9 tests) | 60 and 50 MHz; RTL 10 MHz | 59 / 59 | standard speed (70 us slots) | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 8 | 39 | `swim` | pass |  | tools/judges/test_judge_swim.py (12 tests) | 60 and 50 MHz; RTL 20 MHz | 164 / 164 | low speed: 8 MHz SWIM clock, 22 clocks a bit (2.75 us) | 16 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 9 | 42 | `tlc5620` | pass |  | tools/judges/test_judge_tlc5620.py (9 tests) | 60 and 50 MHz | 63 / 63 | CLK 125 kHz (T = 4 us); datasheet allows 1 MHz | 6 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 10 | 40 | `t55xx` | pass |  | tools/judges/test_judge_t55xx.py (13 tests) | 60 and 50 MHz; RTL 8 MHz | 51 / 51 | 125 kHz field; 0 = 19.5 FC, 1 = 51.5 FC, gaps 10 FC (about 3 kbit/s) | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 11 | 15 | `ir_nec` | pass |  | tools/judges/test_judge_ir_nec.py (35 tests) | 60 and 50 MHz (one frame each); multi-message runs and RTL 1 MHz | 62 / 62 | 38 kHz carrier, 1.125 / 2.25 ms bits, 108 ms a transmission | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 12 | 27 | `pjdl` | pass |  | tools/judges/test_judge_pjdl.py (11 tests) | 60 and 50 MHz; RTL 4 MHz | 82 / 82 | PJDL v4.1 mode 1: 44 us bits, 116 us pads | 14 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 13 | 8 | `dcf77` | pass |  | tools/judges/test_judge_dcf77.py (12 tests) | decode 100 and 50 kHz; lead-in 60 and 50 MHz; RTL 2 kHz (F-005) | 132 / 132 | 1 mark a second, 100 / 200 ms, a frame a minute | 27 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 14 | 4 | `caliper` | pass |  | tools/judges/test_judge_caliper.py (10 tests) | 60 and 50 MHz | 26 / 26 | 12 us bits (83 kHz), a reading every 20.1 ms | 1 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 15 | 10 | `em4100` | pass |  | tools/judges/test_judge_em4100.py (9 tests) | 60 and 50 MHz; RTL 1 MHz | 68 / 68 | RF/64 at 125 kHz: 512 us a bit, Manchester | 1 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 16 | 36 | `spdif` | pass | rate (caveat, not a fail): 46.9 kHz at 60 MHz, 48.8 kHz at 50 MHz | tools/judges/test_judge_spdif.py (10 tests) | 60 and 50 MHz | 89 / 89 | nominal 48 kHz, 128 cells a frame; cell = round(CLK_HZ / 6.144 MHz): 10 / 8 cycles | 6 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 17 | 43 | `usb_power_delivery` | pass |  | tools/judges/test_judge_usb_power_delivery.py (22 tests) | 60 and 50 MHz | 254 / 254 | BMC 300 kbit/s (301.2 at 50 MHz); receives 270 to 330 | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 18 | 7 | `dali` | pass |  | tools/judges/test_judge_dali.py (9 tests) | 60 and 50 MHz; RTL 1.2 MHz | 56 / 56 | 1200 bit/s, Te = 416.67 us, Manchester | 9 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 19 | 16 | `ir_rc5` | pass |  | tools/judges/test_judge_ir_rc5.py (10 tests) | 60 and 50 MHz; RTL and bench 250 kHz | 32 / 32 | half-bit 888.9 us, 64 bit times a frame (demodulated line, no carrier) | 23 (9 + 14) | 2 | keyer-s2 RTL; ISS as keyer-s0 |
| 20 | 37 | `st7735` | pass |  | tools/judges/test_judge_st7735.py (14 tests) | 60 and 50 MHz | 36 / 36 | SCK 1 MHz (RTL and bench case 125 kHz); the datasheet allows up to 15 MHz | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 21 | 34 | `seven_segment` | pass |  | tools/judges/test_judge_seven_segment.py (12 tests) | 60 and 50 MHz; RTL 12 MHz | 208 / 208 | 160 us a character (155 lit, 5 blank): one digit of a MAX7219 scan at 781 Hz | 15 (8 + 7) | 2 | keyer-s2 RTL; ISS as keyer-s0 |
| 22 | 2 | `aud` | pass |  | tools/judges/test_judge_aud.py (21 tests) | 60 and 50 MHz | 219 / 219 | AUDCK 5 cycles a period: 12 MHz at 60 MHz, 10 MHz at 50 MHz (allowed 10 to 20 MHz) | 9 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 23 | 6 | `cjtag` | pass |  | tools/judges/test_judge_cjtag.py (11 tests; fixed FB-006) | 60 and 50 MHz | 131 / 131 | TCKC 100 kHz (no limit fetched; unverified) | 9 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 24 | 14 | `i2s` | pass |  | tools/judges/test_judge_i2s.py (14 tests) | 60 and 50 MHz; bench case SCK 125 kHz | 71 / 71 | SCK 2.5 MHz (the specification's example), 16-bit stereo, 78.1 kHz frames | 7 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 25 | 18 | `ir_sirc` | pass |  | tools/judges/test_judge_ir_sirc.py (16 tests) | 60 and 50 MHz; 2 MHz for the long runs and RTL | 73 / 73 | 600 us units, frames every 45 ms; 40 kHz carrier on uo6 | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 26 | 9 | `dsi` | pass |  | tools/judges/test_judge_dsi.py (11 tests) | 60 and 50 MHz; RTL and bench 250 kHz | 27 / 27 | 1200 bit/s (T = 833.3 us), 17.5 ms frames at least 22.5 ms apart | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 27 | 23 | `miller` | pass |  | tools/judges/test_judge_miller.py (14 tests) | 60 and 50 MHz | 68 / 68 | fc/128 = 105.9 kbit/s, pauses 2.5 us | 1 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 28 | 31 | `sda2506` | pass |  | tools/judges/test_judge_sda2506.py (10 tests) | 60 and 50 MHz; RTL 2 MHz | 72 / 72 | 50 kbit/s (5 us tick), 11 ms programming per erase and write | 5 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 29 | 32 | `sdcard_sd` | pass |  | tools/judges/test_judge_sdcard_sd.py (13 tests) | 60 and 50 MHz | 104 / 104 | SD CLK 250 kHz (identification mode allows up to 400 kHz) | 5 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 30 | 5 | `cec` | pass |  | tools/judges/test_judge_cec.py (14 tests) | 60 and 50 MHz (one frame); 1 MHz full plan; RTL 500 kHz | 62 / 62 | 2.4 ms bits, 4.5 ms start bit | 1 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 31 | 20 | `maple_bus` | pass |  | tools/judges/test_judge_maple_bus.py (13 tests) | 60 and 50 MHz | 131 / 131 | sending 767 ns bits at 60 MHz, 800 ns at 50 MHz (phases of about 250 ns); receiving the Dreamcast's 160 ns phases | 62 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 32 | 3 | `avr_pdi` | pass |  | tools/judges/test_judge_avr_pdi.py (14 tests) | 60 and 50 MHz; RTL and bench PDI 250 kHz | 85 / 85 | PDI_CLK 1 MHz (the manual allows about 10 kHz to over 10 MHz) | 7 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 33 | 29 | `rc_encode` | pass |  | tools/judges/test_judge_rc_encode.py (12 tests) | 60 and 50 MHz (one code); 1 MHz four codes; RTL 200 kHz | 86 / 86 | oscillator period 100 us (short pulse 400 us), 205 ms frames | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 34 | 13 | `graycode` | pass |  | tools/judges/test_judge_graycode.py (10 tests) | 60 and 50 MHz | 36 / 36 | one state every 10 us (25 kHz cycles; the HEDS-5500 allows 100 kHz) | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 35 | 28 | `qi` | pass |  | tools/judges/test_judge_qi.py (14 tests) | 60 and 50 MHz; 1 MHz long packets and RTL | 76 / 76 | 2 kbit/s differential bi-phase (2 kHz +-4 %) | 1 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 36 | 26 | `ook` | pass |  | tools/judges/test_judge_ook.py (9 tests) | 60 and 50 MHz; RTL and bench 250 kHz | 65 / 65 | 1024 bit/s Manchester (Oregon Scientific v3.0) | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 37 | 45 | `xy2-100` | pass |  | tools/judges/test_judge_xy2_100.py (11 tests) | 60 and 50 MHz; bench XY clock 250 kHz | 100 / 100 | 2 MHz clock, 20-bit frames every 10 us | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 38 | 24 | `morse` | pass |  | tools/judges/test_judge_morse.py (25 tests) | 60 and 50 MHz (one character); 250 and 100 kHz text; RTL 50 kHz | 126 / 126 | 5 to 60 WPM (a unit of 240 to 20 ms; 20 WPM by default) | 9 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 39 | 38 | `stepper_motor` | pass |  | tools/judges/test_judge_stepper_motor.py (13 tests) | 60 and 50 MHz | 65 / 65 | steps up to 250 kHz (P = 4 us), periods to 65.535 ms | 7 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 40 | 11 | `em4305` | pass |  | tools/judges/test_judge_em4305.py (12 tests) | 60 and 50 MHz; RTL 6 MHz | 113 / 113 | 125 kHz carrier, field-stop bits of 32 FC (256 us) | 7 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 41 | 19 | `lfast` | pass |  | tools/judges/test_judge_lfast.py (12 tests) | 60 and 50 MHz (RTL 60 MHz) | 89 / 89 | 5 Mbit/s (LFAST low-speed mode; 12 and 10 cycles a bit); bench needs --rate 50e6 or more | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 42 | 30 | `sae_j1850_vpw` | pass |  | tools/judges/test_judge_sae_j1850_vpw.py (14 tests) | 60 and 50 MHz; RTL 4 MHz | 52 / 52 | 10.4 kbit/s (64 and 128 us symbols) | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 43 | 33 | `sdq` | pass |  | tools/judges/test_judge_sdq.py (18 tests) | 60 and 50 MHz; RTL 10 MHz | 81 / 81 | 100 us bit slots (about 10 kbit/s, TI's 60 to 120 us) | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 44 | 22 | `microwire` | pass |  | tools/judges/test_judge_microwire.py (12 tests) | 60 and 50 MHz (RTL 60 MHz) | 199 / 199 | SK 250 kHz (2 us phases) | 15 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| 45 | 1 | `am230x` | pass |  | tools/judges/test_judge_am230x.py (17 tests) | 60 and 50 MHz; timing also 2 MHz; RTL 2 MHz | 70 / 70 | bits of 50 us low and 27 or 70 us released (about 10 to 8 kbit/s) | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |

## Brief item 4: the USB HID keyboard (keyer-s1's 512-word tile 0)

| Protocol | Status | Judge | Clock | Words | Rate | Runs | Hand-ins | Tag |
|---|---|---|---|---|---|---|---|---|
| `usb_hid_keyboard` (sigrok `usb_signalling`, `usb_packet`, `usb_request`) | pass | tools/judges/test_judge_usb_hid_keyboard.py (13 tests) | 60 and 50 MHz (RTL 60 MHz) | 495 / 495 of 512 | USB low speed, 1.5 Mbit/s (40 and 33 cycles a bit) | 14 | 1 | keyer-s1 (tile 0, 512 words): ISS and RTL |

## Tier 2: sigrok's stacked decoders (counted separately)

The order of catalogue.md section 6.6 (drand round 34894612). "Order" is
tier 2's own (T1 to T60); "No." is the tier 2 pool number (6.1). The
decode goes through the lower decoder in "Stacks on" and then the stacked
one.

| Order | No. | Decoder | Stacks on | Status | Reason | Judge | Clock | Words | Rate | Runs | Hand-ins | Tag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| T1 | 38 | `nes_gamepad` | `spi` | pass |  | tools/judges/test_judge_nes_gamepad.py (10 tests) | 60 and 50 MHz | 24 / 24 | set by the console: bits down to about 2.2 us; DATA within the 4021's 320 ns | 5 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T2 | 3 | `ade77xx` | `spi` | pass |  | tools/judges/test_judge_ade77xx.py (10 tests) | 60 and 50 MHz; RTL 24 MHz | 76 / 76 | SCLK 500 kHz (chip allows 10 MHz); DOUT within 500 ns of SCLK rise | 5 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T3 | 19 | `ds28ea00` | `onewire_network` | pass |  | tools/judges/test_judge_ds28ea00.py (11 tests) | 60 and 50 MHz; RTL 8 MHz | 174 / 174 | 1-Wire standard speed (slots 72 to 85 us); a 0 bit pulled within 4 us | 27 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T4 | 39 | `nrf24l01` | `spi` | pass |  | tools/judges/test_judge_nrf24l01.py (10 tests) | 60 and 50 MHz | 85 / 85 | SCK 250 kHz (radio allows 10 MHz; the AD3's 1 MS/s sets it) | 1 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T5 | 36 | `mrf24j40` | `spi` | pass |  | tools/judges/test_judge_mrf24j40.py (14 tests) | 60 and 50 MHz | 60 / 60 | SCK 250 kHz (radio allows about 10 MHz; the AD3's 1 MS/s sets it) | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T6 | 52 | `sipi` | `lfast` | pass |  | tools/judges/test_judge_sipi.py (10 tests) | 60 and 50 MHz | 198 / 198 | LFAST low speed 5 Mbit/s (12 and 10 cycles a bit, edges exact); simulation only on the bench (needs 50 MS/s) | 8 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T7 | 51 | `sdcard_spi` | `spi` | pass |  | tools/judges/test_judge_sdcard_spi.py (14 tests) | 60 and 50 MHz; RTL 24 MHz | 88 / 88 | SCK 250 kHz (cards allow 0 to 25 MHz; the AD3's 1 MS/s sets it) | 7 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T8 | 33 | `midi` | `uart` | pass |  | tools/judges/test_judge_midi.py (13 tests) | 60 and 50 MHz; RTL 4 MHz | 29 / 29 | 31250 baud 8-N-1 (MIDI's only rate) | 5 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T9 | 43 | `ook_oregon` | `ook` | pass |  | tools/judges/test_judge_ook_oregon.py (10 tests) | 1 MHz (six messages) and 60 MHz (one); RTL 250 kHz | 123 / 123 | Oregon v2.1, 1024 bit/s Manchester OOK, each bit doubled, each message sent twice | 10 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T10 | 15 | `dmx512` | `uart` | pass |  | tools/judges/test_judge_dmx512.py (14 tests) | 60 and 50 MHz; RTL 12 MHz | 50 / 50 | 250 kbaud 8-N-2 (DMX's only rate); BREAK 176 us, MAB 16 us | 5 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T11 | 31 | `max72xx` | `spi` | pass |  | tools/judges/test_judge_max72xx.py (10 tests) | 60 and 50 MHz; RTL 12 MHz | 23 / 23 | CLK 100 kHz (chip allows 10 MHz; the AD3's 1 MS/s sets it) | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T12 | 47 | `rfm12` | `spi` | pass |  | tools/judges/test_judge_rfm12.py (12 tests) | 60 and 50 MHz; RTL 250 kHz | 79 / 79 | SPI at slot speed (module needs 25 ns phases); radio 49.26 kbps (1.2 kbps at 250 kHz) | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T13 | 42 | `onewire_network` | `onewire_link` | pass |  | tools/judges/test_judge_onewire_network.py (19 tests) | 60 and 50 MHz; RTL 4 MHz (standard speed) | 187 / 187 | 1-Wire standard speed (slots 85 us) and overdrive (slots 11 us) | 5 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T14 | 18 | `ds243x` | `onewire_network` | pass |  | tools/judges/test_judge_ds243x.py (16 tests) | 60 and 50 MHz; RTL 4 MHz | 130 / 130 | 1-Wire regular speed (slots 70 us) | 25 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T15 | 41 | `nunchuk` | `i2c` | pass |  | tools/judges/test_judge_nunchuk.py (12 tests) | 60 and 50 MHz | 52 / 52 | I2C Fast-mode 400 kHz (the Wii's rate); RTL and bench case at 100 kHz | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T16 | 4 | `adf435x` | `spi` | pass |  | tools/judges/test_judge_adf435x.py (10 tests) | 60 and 50 MHz | 30 / 30 | SPI write-only, CLK 200 kHz (the bench's 1 MS/s sets the margins; the datasheet allows MHz) | 1 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T17 | 55 | `st25r39xx_spi` | `spi` | pass |  | tools/judges/test_judge_st25r39xx_spi.py (12 tests) | 60 and 50 MHz | 54 / 54 | SPI mode 1, SCLK 250 kHz | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T18 | 59 | `x2444m` | `spi` | pass |  | tools/judges/test_judge_x2444m.py (13 tests) | 60 and 50 MHz | 75 / 75 | SK 250 kHz (the chip allows 1 MHz); 5 ms wait after STO | 8 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T19 | 13 | `cc1101` | `spi` | pass |  | tools/judges/test_judge_cc1101.py (9 tests) | 60 and 50 MHz | 36 / 36 | SPI mode 0, SCLK about 238 kHz (limit 250 kHz) | 8 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T20 | 45 | `pca9571` | `i2c` | pass |  | tools/judges/test_judge_pca9571.py (13 tests; decoder through the FB-015 shim) | 60 and 50 MHz | 56 / 56 | I2C Standard-mode, 100 kHz | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T21 | 28 | `lm75` | `i2c` | pass |  | tools/judges/test_judge_lm75.py (23 tests; temperature reads only, see log) | 60 and 50 MHz | 37 / 37 | I2C 100 kHz and 400 kHz | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T22 | 1 | `ad5626` | `spi` | pass |  | tools/judges/test_judge_ad5626.py (14 tests) | 60 and 50 MHz | 36 / 36 | SPI mode 3, SCLK 1 MHz (250 kHz in the RTL and bench case) | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T23 | 50 | `sbus_futaba` | `uart` | pass |  | tools/judges/test_judge_sbus_futaba.py (10 tests; wire facts from hobbyist sources) | 60 and 50 MHz; RTL 10 MHz | 61 / 61 | 100000 bit/s 8E2 inverted, a frame every 7 ms | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T24 | 5 | `adns5020` | `spi` | pass |  | tools/judges/test_judge_adns5020.py (10 tests) | 60 and 50 MHz | 58 / 58 | SCLK 250 kHz, SPI mode 3 on a shared SDIO line | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T25 | 35 | `modbus` | `uart` | pass |  | tools/judges/test_judge_modbus.py (15 tests) | 60 and 50 MHz; RTL 4.8 MHz | 130 / 130 | 19200 bit/s 8E1, CRC-16 in firmware | 15 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T26 | 25 | `jtag_ejtag` | `jtag` | pass |  | tools/judges/test_judge_jtag_ejtag.py (11 tests) | 60 and 50 MHz | 75 / 75 | TCK 250 kHz | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T27 | 24 | `hdcp` | `i2c` | fail | other: the HDCP specification says implementing it requires a licence from Digital Content Protection LLC, so the firmware and judge are out of the entry (F-013; it had passed 17 of 17 on hand-in 1) | (removed, F-013) | 60 and 50 MHz | 68 / 68 | I2C Standard-mode, about 91 kHz (50 to 100 kHz allowed) | 7 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T28 | 27 | `lin` | `uart` | pass |  | tools/judges/test_judge_lin.py (13 tests) | 60 and 50 MHz; RTL 2 MHz | 82 / 82 | 19200 bit/s | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T29 | 12 | `avr_isp` | `spi` | pass |  | tools/judges/test_judge_avr_isp.py (11 tests; MISO limit 1 us, see log) | 60 and 50 MHz | 49 / 49 | SCK 125 kHz, SPI mode 0 | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T30 | 10 | `arm_tpiu` | `uart` | pass |  | tools/judges/test_judge_arm_tpiu.py (11 tests) | 60 and 50 MHz; RTL 30 MHz | 151 / 151 | SWO UART 115200 baud 8N1 | 5 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T31 | 11 | `atsha204a` | `i2c` | pass |  | tools/judges/test_judge_atsha204a.py (13 tests) | 60 and 50 MHz; RTL 12 MHz | 165 / 165 | I2C Standard-mode, about 95 kHz; CRC-16 in firmware | 8 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T32 | 37 | `mxc6225xu` | `i2c` | pass |  | tools/judges/test_judge_mxc6225xu.py (10 tests; device facts mostly unverified) | 60 and 50 MHz | 82 / 82 | I2C Standard-mode, 100 kHz | 6 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T33 | 23 | `enc28j60` | `spi` | pass |  | tools/judges/test_judge_enc28j60.py (10 tests; reads judged in simulation only) | 60 and 50 MHz; RTL 6 MHz | 112 / 112 | SPI mode 0, SCK 1 MHz (100 kHz in the RTL and bench case) | 8 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T34 | 49 | `rtc8564` | `i2c` | pass |  | tools/judges/test_judge_rtc8564.py (14 tests) | 60 and 50 MHz | 62 / 62 | I2C Standard-mode, 100 kHz | 7 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T35 | 60 | `xfp` | `i2c` | pass |  | tools/judges/test_judge_xfp.py (13 tests; map read once, in order) | 60 and 50 MHz | 90 / 90 | I2C Fast-mode 400 kHz and Standard-mode 100 kHz, with clock stretching | 6 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T36 | 56 | `tca6408a` | `i2c` | pass |  | tools/judges/test_judge_tca6408a.py (10 tests; decoder through the FB-015 shim) | 60 and 50 MHz | 83 / 83 | I2C Standard-mode, 100 kHz | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T37 | 57 | `usb_packet` | `usb_signalling` | pass |  | tools/judges/test_judge_usb_packet.py (13 tests) | 60 and 50 MHz | 124 / 124 | USB low speed, 1.5 Mbit/s | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T38 | 14 | `cfp` | `mdio` | pass |  | tools/judges/test_judge_cfp.py (11 tests; Clause 45 timing from Clause 22 sources, unverified) | 60 and 50 MHz | 61 / 61 | MDIO, MDC 1 MHz (250 kHz in the RTL case); 4 MHz not judged | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T39 | 46 | `pjon` | `pjon_link` | pass |  | tools/judges/test_judge_pjon.py (11 tests; CRC8 and CRC32 details from the decoder) | 60 and 50 MHz; RTL 8 MHz | 179 / 179 | PJDL mode 1 (44 us bits, 116 us pads) | 7 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T40 | 2 | `ad79x0` | `spi` | pass |  | tools/judges/test_judge_ad79x0.py (13 tests; data valid 250 ns, not the datasheet's 40 ns) | 60 and 50 MHz; RTL 6 MHz | 15 / 15 | SPI mode 0, SCLK 1 MHz (20 kHz in the RTL and bench case) | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T41 | 32 | `mcp230xx` | `i2c` | pass |  | tools/judges/test_judge_mcp230xx.py (16 tests; ACK/NACK checked by the expander model, which the decoder ignores) | 60 and 50 MHz; RTL 60 MHz | 101 / 101 | I2C Standard-mode, SCL under 100 kHz | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T42 | 20 | `edid` | `i2c` | pass |  | tools/judges/test_judge_edid.py (14 tests; graphics-card master model) | 60 and 50 MHz; RTL 10 MHz | 171 / 171 | I2C Standard mode, 100 kHz | 4 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T43 | 40 | `nrf905` | `spi` | pass |  | tools/judges/test_judge_nrf905.py (16 tests; chip model on MISO) | 60 and 50 MHz; RTL 8 MHz | 54 / 54 | SPI mode 0, SCK 100 kHz | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T44 | 54 | `ssi32` | `spi` | pass |  | tools/judges/test_judge_ssi32.py (15 tests; slave model on MISO) | 60 and 50 MHz; RTL 8 MHz | 46 / 46 | SPI mode 0, SCK 100 kHz | 3 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T45 | 9 | `arm_itm` | `uart` | pass |  | tools/judges/test_judge_arm_itm.py (10 tests; no line model) | 60 and 50 MHz; RTL 12 MHz | 39 / 39 | UART 115200 8N1 | 2 | 1 | keyer-s2 RTL; ISS as keyer-s0 |
| T46 | 21 | `eeprom24xx` | `i2c` | pass |  | tools/judges/test_judge_eeprom24xx.py (9 tests; EEPROM line model) | 60 and 50 MHz; RTL 60 MHz | 107 / 107 | I2C 97 kHz (Standard mode) | 11 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T47 | 48 | `rgb_led_spi` | `spi` | pass |  | tools/judges/test_judge_rgb_led_spi.py (14 tests; no line model) | 60 and 50 MHz; RTL 60 MHz | 30 / 30 | SCK 100 kHz | 4 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T48 | 26 | `jtag_stm32` | `jtag` | pass |  | tools/judges/test_judge_jtag_stm32.py (11 tests; a model of the STM32F10x scan chain) | 60 and 50 MHz; RTL 20 MHz | 125 / 125 | TCK 100 kHz | 4 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T49 | 30 | `ltc26x7` | `i2c` | pass |  | tools/judges/test_judge_ltc26x7.py (10 tests; a model of the LTC2607 at 33h) | 60 and 50 MHz; RTL 60 MHz | 48 / 48 | SCL 100 kHz (Standard-mode) | 3 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T50 | 53 | `spiflash` | `spi` | pass |  | tools/judges/test_judge_spiflash.py (9 tests; a model of the MX25L1605D) | 60 and 50 MHz; RTL 60 MHz | 89 / 89 | SCK 1 MHz (also judged at 250 kHz) | 6 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T51 | 58 | `usb_request` | `usb_packet` | pass |  | tools/judges/test_judge_usb_request.py (15 tests; a USB host model on the pair) | 60 and 50 MHz; RTL 60 MHz | 157 / 157 | low speed, 1.5 Mbit/s (40 and 33 cycles a bit) | 5 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T52 | 6 | `adxl345` | `spi` | pass |  | tools/judges/test_judge_adxl345.py (12 tests; a mode-3 SPI master model) | 60 and 50 MHz; RTL 60 MHz | 42 / 42 | SCLK 1 MHz (RTL and bench 250 kHz) | 2 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T53 | 29 | `ltc242x` | `spi` | pass |  | tools/judges/test_judge_ltc242x.py (14 tests; no model: the part drives every line) | 60 and 50 MHz; RTL 1 MHz | 40 / 40 | SCK 38.4 kHz (internal oscillator 307.2 kHz), a frame every 67.5 ms | 9 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T54 | 17 | `ds2408` | `onewire_network` | pass |  | tools/judges/test_judge_ds2408.py (9 tests; a 1-Wire master model) | 60 and 50 MHz; RTL 8 MHz | 125 / 125 | 1-Wire standard speed (AN126 timing, 70 us slots) | 1 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T55 | 44 | `pan1321` | `uart` | pass |  | tools/judges/test_judge_pan1321.py (9 tests; a PAN1321 module model) | 60 and 50 MHz; RTL 12 MHz | 74 / 74 | 115200 baud 8N1 (the module answers at 115044) | 3 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T56 | 16 | `ds1307` | `i2c` | pass |  | tools/judges/test_judge_ds1307.py (10 tests; an I2C controller model) | 60 and 50 MHz; RTL 60 MHz | 52 / 52 | I2C standard mode, 100 kHz | 5 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T57 | 8 | `arm_etmv3` | `uart` | pass |  | tools/judges/test_judge_arm_etmv3.py (11 tests; no model: Keyer drives the only line) | 60 and 50 MHz; RTL 60 MHz | 196 / 196 | SWO UART 115200 baud 8N1 | 1 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T58 | 22 | `eeprom93xx` | `microwire` | pass |  | tools/judges/test_judge_eeprom93xx.py (11 tests; a Microwire master model) | 60 and 50 MHz; RTL 60 MHz | 80 / 80 | Microwire READ, SK 1 MHz and jittered 0.5 to 2 us half periods | 9 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T59 | 34 | `mlx90614` | `i2c` | pass |  | tools/judges/test_judge_mlx90614.py (12 tests; an SMBus device model and monitor) | 60 and 50 MHz; RTL 60 MHz | 79 / 79 | SMBus 100 kHz class (SCL 50 to 100 kHz) | 4 | 1 | keyer-s3 RTL; ISS as keyer-s0 |
| T60 | 7 | `amulet_ascii` | `uart` | pass |  | tools/judges/test_judge_amulet_ascii.py (10 tests; an Amulet display model answering on ui3) | 60 and 50 MHz; RTL 60 MHz | 75 / 75 | 115200 baud 8N1 | 4 | 1 | keyer-s3 RTL; ISS as keyer-s0 |

## Serializer mode 3: three SPI masters again, on tile 0 (F-013 4)

Three tier 2 SPI masters written a second time, blind, by fresh writers,
with every SCK and MOSI edge made by the serializer's SPI master (mode 3,
SEMANTICS 15.8; the writers' guide is `docs/SPI_MODE3.md`), in tile 0's
512 words. Each has its own judge from a fresh judge writer, which also
checks, from the simulator's state, that the serializer made every edge,
and measures the SCK reached. "SCK, bit-banged" is the first version's row
in tier 2 above. Not counted in the tiers.

| Base | Id | Status | Judge | Clock | Words | SCK, mode 3 (at 60 / 50 MHz) | SCK, bit-banged | Runs | Hand-ins | Tag |
|---|---|---|---|---|---|---|---|---|---|---|
| T50 `spiflash` | `spiflash_m3` | pass | tools/judges/test_judge_spiflash_m3.py (15 tests; the MX25L1605D model, MISO 18 ns after SCK falls) | 60 and 50 MHz; RTL 60 MHz | 65 / 65 | 15 MHz / 12.5 MHz (T = 2; T = 1 fails the MISO rule T8) | 1 MHz | 2 | 1 | keyer-s3 RTL, tile 0; ISS as keyer-s3 |
| T7 `sdcard_spi` | `sdcard_spi_m3` | pass | tools/judges/test_judge_sdcard_spi_m3.py (22 tests; the card's output delay 14 ns / 50 ns, unverified, KT7m3.1) | 60 and 50 MHz; RTL 60 MHz | 100 / 100 | data 15 MHz / 12.5 MHz (T = 2, the MISO rule; identification 250 kHz, within 100 to 400 kHz) | 250 kHz | 5 | 1 | keyer-s3 RTL, tile 0; ISS as keyer-s3 |
| T4 `nrf24l01` | `nrf24l01_m3` | pass | tools/judges/test_judge_nrf24l01_m3.py (16 tests; the radio model, MISO Tcd 55 ns + 10 ns pad after SCK falls) | 60 and 50 MHz; RTL 60 MHz | 86 / 86 | 7.5 MHz / 6.25 MHz (T = 4, the MISO rule; the radio allows 10 MHz) | 250 kHz | 5 | 1 | keyer-s3 RTL, tile 0; ISS as keyer-s3 |

## Tier 3: protocols outside sigrok, judged by an independent model

Not started.

## Other firmware in `fw/`: demos, engine examples and bench helpers

Not protocols of the catalogue and not counted in any tally above. Each
has its own test.

| File | What it is | Test |
|---|---|---|
| `fw/bitflip.s` | fault injection on a UART line passed through the crossbar: one thread flips one bit | tools/test_fw_xbar_v2.py, test/test_xbar2.py |
| `fw/fault_at.s` | the fault matrix's helper: waits for a line's first change, then a delay, then flips for a set time (docs/faults.md) | tools/test_faults.py, tools/test_quickstart.py |
| `fw/i2c_meddle.s` | a third core on a shared I2C bus that breaks the next transfer on purpose | tools/test_fw_xbar_v2.py |
| `fw/capture_demo.s` | the capture and replay engines on an I2C write (docs/CAPTURE.md) | test/test_host.py (on the RTL) |
| `fw/eth_10bt_echo.s` | 10BASE-T receive and echo: every frame with a good FCS is sent back | tools/test_fw_eth_10bt_echo.py |
| `fw/spi_ser_master.s` | an SPI master on the serializer's mode 3 | tools/test_ser_spi.py |
| `fw/melody.s`, `fw/song.s` | the song demo: MIDI on one thread, a buzzer and a WS2812 stick on the other, streamed from the host | tools/test_melody.py, tools/test_song.py |
| `fw/sle44xx_reader.s` | the card reader for `fw/sle44xx.s` on another tile of the same chip (the bench's two-tile run) | tools/test_sle44xx_loop.py |
| `fw/lines.s` | the bench's wire check: every output toggles at a rate of its own | tools/test_bench_lines.py |
| `fw/reset_mark.s` | the bench's reset mark: a second tile raises one pin when the tile under test starts | tools/test_bench_marathon.py |
