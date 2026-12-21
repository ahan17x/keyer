# Upstream drafts: sigrok decoders

Short reports of defects found in outside decoders while judging Keyer's
firmware (F-011 d in `docs/FACTORY_LOG.md`), for Ahan to post himself.
`../README.md` ranks all 28 and puts six first.
Each one is reproduced on the pinned libsigrokdecode commit
`71f451443029322d57376214c330b518efd84f88` (FACTS M53) with sigrok-cli
0.7.2 and has a minimal capture next to it. Run them with
`SIGROKDECODE_DIR` pointing at that commit's `decoders/` folder
(`scripts/sigrok_decoders.sh` fetches it to `~/.cache/keyer-sigrok/71f4514`).

| Draft | Decoder | Kind | Capture |
|---|---|---|---|
| [pjon-truncated-frame.md](pjon-truncated-frame.md) | `pjon` | broken frame accepted | `pjon-whole.vcd`, `pjon-truncated.vcd` |
| [edid.md](edid.md) | `edid` | valid frame mis-decoded (chromaticity); crash (256-byte read) | `edid-block0.vcd`, `edid-256.vcd` |
| [ssi32.md](ssi32.md) | `ssi32` | crash (no MISO; SIZE above msgsize - 4) | `ssi32-ctrl.vcd`, `ssi32-mosi-only.vcd`, `ssi32-size61.vcd` |
| [output-logic.md](output-logic.md) | `pca9571`, `tca6408a` | cannot start on libsigrokdecode 0.5.3 (FB-015) | `pca9571-write.vcd` |
| [xfp.md](xfp.md) | `xfp` | crash (any non-zero AUX threshold) | `xfp-aux-zero.vcd`, `xfp-aux-set.vcd` |
| [nrf905.md](nrf905.md) | `nrf905` | crash (command with no data byte); label RW_PW for RX_PW | `nrf905-empty-payload.vcd`, `nrf905-rx-pw.vcd` |
| [enc28j60.md](enc28j60.md) | `enc28j60` | missing warning (em dash against hyphen) | `enc28j60-unimplemented.vcd` |
| [mcp230xx.md](mcp230xx.md) | `mcp230xx` | valid frame mis-decoded (BANK = 1 IODIRB) | `mcp23017-bank1.vcd` |
| [rtc8564.md](rtc8564.md) | `rtc8564` | crash (past register 0Fh); other devices decoded as the RTC | `rtc8564-past-0f.vcd`, `rtc8564-other-device.vcd` |
| [atsha204a.md](atsha204a.md) | `atsha204a` | broken frame accepted (CRC never checked); crash (unknown opcode) | `atsha204a-crc.vcd`, `atsha204a-opcode.vcd` |
| [sdcard_sd.md](sdcard_sd.md) | `sdcard_sd` | broken frame accepted (CRC7 never checked) | `sdcard_sd-cmd0-crc.vcd` |
| [am230x.md](am230x.md) | `am230x` | broken frame shown without a warning | `am230x-good.vcd`, `am230x-bad-bit.vcd` |
| [qi.md](qi.md) | `qi` | valid packets lost (every even-length packet); crash (PCH 06h, XID 81h); checksum errors in the "checksum OK" class | `qi-checksum.vcd`, `qi-srq-then-ce.vcd`, `qi-xid-then-ce.vcd`, `qi-pch.vcd` |
| [sdcard_spi.md](sdcard_spi.md) | `sdcard_spi` | crash (CMD55 then CMD0) | `sdcard_spi-acmd41.vcd`, `sdcard_spi-cmd55-cmd0.vcd` |
| [sigrok-cli-jsontrace.md](sigrok-cli-jsontrace.md) | sigrok-cli (not a decoder) | invalid JSON (quotes, newlines unescaped; FB-010, FB-016) | `nrf24l01-r-status.vcd`, `mxc6225xu-read.vcd` |
| [jtag.md](jtag.md) | `jtag` | valid scan mis-decoded (one extra bit per Pause) | `jtag-dr8.vcd`, `jtag-dr8-pause.vcd` |
| [jtag_ejtag.md](jtag_ejtag.md) | `jtag_ejtag` | valid scans mis-decoded (labelled one scan late, under the next instruction) | `jtag_ejtag-idcode-control.vcd` |
| [rfm12.md](rfm12.md) | `rfm12` | crash (Frequency Setting: IndexError; Synchron Pattern: NameError) | `rfm12-config.vcd`, `rfm12-frequency.vcd`, `rfm12-synchron.vcd` |
| [avr_isp.md](avr_isp.md) | `avr_isp` | crash (KeyError on a vendor code other than 1Eh/00h; its own warning unreachable) | `avr_isp-sig-1e.vcd`, `avr_isp-sig-ff.vcd` |
| [ltc26x7.md](ltc26x7.md) | `ltc26x7` | hang (general call, any address 00h-0Fh); KeyError on a reserved command | `ltc26x7-write.vcd`, `ltc26x7-general-call.vcd`, `ltc26x7-reserved.vcd` |
| [jtag_stm32.md](jtag_stm32.md) | `jtag_stm32` | valid write mis-decoded (ABORT read from TDO, wrong bit, always warns) | `jtag_stm32-abort.vcd`, `jtag_stm32-bypass.vcd` |
| [adxl345.md](adxl345.md) | `adxl345` | valid reads mis-decoded (an axis value from another axis's or transaction's low byte) | `adxl345-burst.vcd`, `adxl345-x0-then-y1.vcd` |
| [ltc242x.md](ltc242x.md) | `ltc242x` | a valid frame mis-decoded (the 0- code as -3.000003 V) | `ltc242x-zero.vcd` |
| [ds2408.md](ds2408.md) | `ds2408` | valid frames mis-decoded (the first byte after F5h and after C3h not shown) | `ds2408-car.vcd`, `ds2408-ral.vcd` |
| [pan1321.md](pan1321.md) | `pan1321` | crash (ValueError on a comma in AT+JSDA data) | `pan1321-jsda-ok.vcd`, `pan1321-jsda-comma.vcd` |
| [ds1307.md](ds1307.md) | `ds1307` | valid frames mis-decoded (a pointer-only write as "Written date/time" with -1 fields; the read after it not decoded) | `ds1307-random-read.vcd`, `ds1307-pointer-then-read.vcd` |
| [arm_etmv3.md](arm_etmv3.md) | `arm_etmv3` | valid frames mis-decoded (a one-byte branch keeps the old bit 6; exception 0x18 shown as IRQ0) | `etmv3-branch-1byte.vcd`, `etmv3-branch-2byte.vcd`, `etmv3-exc-08.vcd`, `etmv3-exc-18.vcd` |
| [mlx90614.md](mlx90614.md) | `mlx90614` | a valid frame not decoded (the data sheet's read word: Sr then address read) | `mlx90614-read-word.vcd`, `mlx90614-write-form.vcd` |

Checked and not drafted, because no valid frame reaches the defect
(`docs/FACTORY_LOG.md`, worklog of 2026-12-18): `st25r39xx_spi`'s
NameError (only on mode bytes the datasheet marks RFU), `arm_tpiu`'s
missing halfword sync (generated only in continuous mode; the decoder
reads SWO), `jtag_ejtag`'s exception on a FASTDATA scan under 33 bits
(FASTDATA is 33 bits). Where to post: `docs/FACTORY.md`, Questions 5.
