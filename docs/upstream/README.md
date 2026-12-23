# Upstream reports: drafts for Ahan to post

Defects in outside tools found while building and judging Keyer. Each is a
draft with a minimal capture, for Ahan to read and post himself; no session
posts anything (F-011 d, F-012 5 in `docs/FACTORY_LOG.md`). Where to post
is Ahan's choice (`docs/FACTORY.md`, Questions for Ahan 5).

- `sigrok/`: 28 drafts against sigrok's protocol decoders and sigrok-cli,
  each reproduced on the pinned libsigrokdecode commit `71f4514` with
  sigrok-cli 0.7.2 (how to run them: `sigrok/README.md`).
- `tt-sram-psm-issue.md`: the Tiny Tapeout SRAM example's IR-drop report
  (the hardware session's draft, D-067); not in the ranking below.

## Read these six first

Ranked by how important the defect is (how many users meet it on valid
traffic, and how bad the result is: a hang, then a silently wrong value,
then a crash, then a missing warning, then a label) and how clear the
report is (a small capture, the output, the expected output in one line,
and a proposed fix). The full ranking of all 28 is below.

1. **[`jtag`](sigrok/jtag.md): a scan that passes through Pause-DR or
   Pause-IR gains one bit per pass.** The base JTAG decoder, so every
   decoder stacked on it (`jtag_stm32`, `jtag_ejtag`) inherits the wrong value, with no warning. The capture is one 8-bit DR
   scan, A5h, with and without a pause: `0xa5, 8 bits` against `0x145, 9
   bits`. The fix is a change to one condition.
2. **[`edid`](sigrok/edid.md): a 256-byte read crashes the decoder;
   green and white chromaticity lose their two low bits.** EDID is read on
   every display connection, and reading block 0 with its extension in one
   transfer is ordinary. The chromaticity defect is on every block. Two
   captures, both valid EDID (checksums correct). It could go in as two
   reports.
3. **[`sdcard_spi`](sigrok/sdcard_spi.md): CMD55 then CMD0 (or any
   handled command other than 41) raises AttributeError.** A host that
   retries the card's start-up after CMD55 stops the decoder for the rest
   of the capture. A widely used decoder; a two-command capture; the
   missing handler names are in the report.
4. **[sigrok-cli `--protocol-decoder-jsontrace`](sigrok/sigrok-cli-jsontrace.md):
   annotation text is written into JSON strings unescaped.** Any decoder
   text holding a double quote, a backslash or a newline (two shown:
   `nrf24l01` and `mxc6225xu`) makes the whole trace invalid JSON. It
   affects every user of the JSON trace, whatever the decoder; the code is
   the same on sigrok-cli's current master, and the fix is to escape the
   two strings.
5. **[`qi`](sigrok/qi.md): every packet with an even number of bytes
   vanishes; checksum errors are filed in the "checksum OK" class.** In Qi
   wireless charging, Specific Request (20h) and Extended Identification
   (81h) are among the packets never shown, with nothing in their place.
   The checksum class is a one-character fix. Captures for both.
6. **[`avr_isp`](sigrok/avr_isp.md): a vendor code other than 1Eh or 00h
   raises KeyError instead of the decoder's own warning.** The commonest
   failure of AVR programming, a target that does not answer (MISO high,
   FFh), stops the decoder, and its "Vendor code was not 0x1e" warning
   can then never fire. Two captures; the fix is a `.get()`.

## All 28, ranked

| Rank | Draft | Decoder | The defect | Why this rank |
|---|---|---|---|---|
| 1 | [jtag.md](sigrok/jtag.md) | `jtag` | a scan through Pause gains one bit per pass | base decoder; silent wrong values; stacked decoders inherit it |
| 2 | [edid.md](sigrok/edid.md) | `edid` | 256-byte read crashes; chromaticity loses two low bits | every display; an ordinary read |
| 3 | [sdcard_spi.md](sigrok/sdcard_spi.md) | `sdcard_spi` | CMD55 then CMD0 raises | widely used; an ordinary retry stops decoding |
| 4 | [sigrok-cli-jsontrace.md](sigrok/sigrok-cli-jsontrace.md) | sigrok-cli | JSON trace not escaped | every decoder's JSON trace; one-line fix |
| 5 | [qi.md](sigrok/qi.md) | `qi` | even-length packets lost; checksum class wrong | valid packets silently lost |
| 6 | [avr_isp.md](sigrok/avr_isp.md) | `avr_isp` | KeyError on vendor code FFh | the commonest failure case crashes the decoder |
| 7 | [ltc26x7.md](sigrok/ltc26x7.md) | `ltc26x7` | a general call hangs sigrok-cli; reserved command raises | a hang, but only with this decoder stacked on a bus with a general call |
| 8 | [mlx90614.md](sigrok/mlx90614.md) | `mlx90614` | the device's real read word is never decoded | the decoder cannot read its own device; its code calls itself a quick hack |
| 9 | [jtag_ejtag.md](sigrok/jtag_ejtag.md) | `jtag_ejtag` | each DR scan decoded under the next instruction | every scan mislabelled; MIPS users only |
| 10 | [sdcard_sd.md](sigrok/sdcard_sd.md) | `sdcard_sd` | CRC7 shown, never checked | a bad command looks good; a missing feature more than a bug |
| 11 | [atsha204a.md](sigrok/atsha204a.md) | `atsha204a` | CRC never checked; unknown opcode raises | a security chip's traffic accepted unchecked |
| 12 | [mcp230xx.md](sigrok/mcp230xx.md) | `mcp230xx` | BANK = 1: IODIRB at 0Bh, not 10h | one-character fix; BANK = 1 is the less common mode |
| 13 | [adxl345.md](sigrok/adxl345.md) | `adxl345` | an axis value from another axis's low byte | wrong values outside burst reads |
| 14 | [rtc8564.md](sigrok/rtc8564.md) | `rtc8564` | past register 0Fh raises; other devices decoded as the RTC | crash and false decodes on a shared bus |
| 15 | [output-logic.md](sigrok/output-logic.md) | `pca9571`, `tca6408a` | cannot start on libsigrokdecode 0.5.3 | a release-compatibility issue; may already be known |
| 16 | [jtag_stm32.md](sigrok/jtag_stm32.md) | `jtag_stm32` | ABORT from TDO, the wrong bit, always warns | three faults in one handler; narrow |
| 17 | [arm_etmv3.md](sigrok/arm_etmv3.md) | `arm_etmv3` | one-byte branch keeps old bit 6; exception number misread | silent wrong addresses in trace; few ETMv3 users |
| 18 | [ds1307.md](sigrok/ds1307.md) | `ds1307` | pointer-only write shown with -1 fields; the read after it lost | a legal read form mis-decoded |
| 19 | [rfm12.md](sigrok/rfm12.md) | `rfm12` | two power-on default commands raise | any start-up sequence crashes it; old part |
| 20 | [nrf905.md](sigrok/nrf905.md) | `nrf905` | empty command raises; RX_PW labelled RW_PW | crash on an edge case; a typo |
| 21 | [ssi32.md](sigrok/ssi32.md) | `ssi32` | raises without MISO, and on SIZE above msgsize - 4 | crash; narrow protocol |
| 22 | [xfp.md](sigrok/xfp.md) | `xfp` | any non-zero AUX threshold raises | crash; narrow |
| 23 | [ds2408.md](sigrok/ds2408.md) | `ds2408` | first byte after F5h and C3h dropped | one byte missing per command |
| 24 | [pjon-truncated-frame.md](sigrok/pjon-truncated-frame.md) | `pjon` | a truncated frame shown as valid | missing warning; niche protocol |
| 25 | [ltc242x.md](sigrok/ltc242x.md) | `ltc242x` | the 0- code shown as -3.000003 V | one code value |
| 26 | [am230x.md](sigrok/am230x.md) | `am230x` | a broken frame shows partial data, no warning | missing warning |
| 27 | [pan1321.md](sigrok/pan1321.md) | `pan1321` | a comma in AT+JSDA data raises | crash on an edge case; old module |
| 28 | [enc28j60.md](sigrok/enc28j60.md) | `enc28j60` | em dash against hyphen: a warning never fires | cosmetic; a one-character fix |

The ranking is a judgment from the drafts (2026-12-21), not a measured
count of users. The top six were run again on 2026-12-21 with sigrok-cli
0.7.2 and the pinned decoders, and each still shows the output its draft
gives (`jtag` 0x145 9 bits; `edid` IndexError on the 256-byte read;
`sdcard_spi` AttributeError `handle_acmd0`; sigrok-cli's JSON trace
refused by Python's `json`; `qi` nothing for the Specific Request;
`avr_isp` KeyError 255). The other 22 were not run again.
