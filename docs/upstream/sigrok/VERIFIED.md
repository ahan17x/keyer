# sigrok drafts: independent verification

Checked by a QA session on 2026-12-24, independently of the firmware session
that wrote the drafts. All 28 drafts are covered. The first six were checked
by the session itself. The other 22 were split among four of its subagents,
each with the same rules. The session re-ran every unpatched command in the
table and applied all the patches together. Each draft `.md` was read only for its claim; none of its
`.vcd` captures, command lines or harness files were used. Nothing was posted
anywhere.

**Upstream used.**
- libsigrokdecode master `71f451443029322d57376214c330b518efd84f88`
  (2024-10-01). The same head on `git://sigrok.org/libsigrokdecode` and on the
  GitHub mirror. It is the drafts' pinned commit, so `git log 71f4514..master`
  is empty: no decoder has changed since.
- sigrok-cli master `f44dd91347e7ac797cefc23162b9fcf0b7329f1f` (2024-08-26),
  the same on sigrok.org and the mirror.
- sigrok-test master `fc52cda196a4ee9fa536393dacd58eacde1f0754` (2024-10-01).
- sigrok-dumps master `0ad13477abc959d37fc9a5acbd23901c371c9c76` (2024-10-07),
  for the existing tests.

**Tools.** sigrok-cli 0.7.2 (Homebrew, `/opt/homebrew/bin/sigrok-cli`) with
libsigrok 0.5.2 and libsigrokdecode 0.5.3, which runs the decoders on
Python 3.15. Current master's decoders load on this library without errors.
sigrok-test's `runtc`/`pdtest` were built from sigrok-test master against the
installed libraries and used to make and check the expected `.output` files.
sigrok-cli master was also built by hand from its 8 C files against the same
libraries. That build was used only to confirm the JSON defect on master and
to test the patch.

**Inputs.** Every capture was written from scratch by the `make_capture.py`
in its folder (Python 3, standard library, writes VCD) and converted with
`sigrok-cli -i x.vcd -o x.sr`. Each `test.conf` names the path the `.sr`
would take in sigrok-dumps (`<dir>/synthetic/...`).

**Status.**
- *Confirmed*: current master shows the defect on our own input.
- *Not reproduced*: it does not, with what we tried.
- *Already fixed upstream*: a commit on master or a closed bug fixes it.
- *Not a decoder defect*: documented or intended behaviour, a missing
  feature rather than wrong output, or a question that needs a document not
  fetched this session ("unverified for FACTS"). These rows have no patch.

None of the findings is already fixed. `git log` shows no commit since the
pin. sigrok's Bugzilla could not be read on 2026-12-24: `https://sigrok.org/bugzilla/`
returned 403, and `buglist.cgi?quicksearch=...` returned 404, to both curl
and a web fetcher. The GitHub mirror's pull requests were read with `gh`
(read only, no accounts needed): none is merged for these findings, and the
open ones are noted per draft below.

**Running the commands.** From the repository root:

```sh
git clone https://github.com/sigrokproject/libsigrokdecode /tmp/lsd
git -C /tmp/lsd checkout 71f451443029322d57376214c330b518efd84f88
export SIGROKDECODE_DIR=/tmp/lsd/decoders
P=docs/upstream/sigrok/patches
# to see the patched behaviour: git -C /tmp/lsd am "$PWD"/$P/<draft>/0*.patch
```

Each folder also holds `unpatched-vs-patched.diff`, the difference in the
expected output between master and master with the patch. In each folder,
`0*.patch` is the libsigrokdecode (or sigrok-cli) fix, and
`sigrok-test-0001-*.patch` adds the `test.conf` entry and the expected
outputs to sigrok-test. Each new test's `.sr` is in the folder, named as in
its `test.conf`, and still has to be added to sigrok-dumps.

Each folder's patches apply with `git am` to the commits above. All of them
also apply together, in folder order: 37 decoder patches on libsigrokdecode
71f4514 and 26 sigrok-test patches on fc52cda.

With all of them applied, sigrok-test was run for every decoder they touch:
jtag, jtag_ejtag, jtag_stm32, cjtag, edid, sdcard_spi, qi, avr_isp,
ltc26x7, mlx90614, mcp230xx, adxl345, rtc8564, atsha204a, arm_etmv3,
ds1307, rfm12, nrf905, ssi32, enc28j60, xfp, ds2408, pjon, pjdl, am230x
and pan1321. Of 96 tests, new and old, 92 pass. The four that fail are the
old avr_isp tests that already fail on master (see the avr_isp note).
Without the patches, every new test fails (the new ltc26x7 test hangs).

Some sigrok-test patches also update existing expected outputs that encode
a defect: edid (chromaticity), jtag_ejtag (`ejtag_sigrok`, a separate
415 kB `sigrok-test-0002` patch), nrf905 (RW_PW) and xfp (sample
ranges).

| Draft | Finding | Status | Command that shows it | Patch file |
|---|---|---|---|---|
| `jtag.md` | A scan through Pause-DR/IR gains one bit per pass | confirmed | `sigrok-cli -i $P/jtag/jtag_pause.sr -P jtag:tdi=tdi:tdo=tdo:tck=tck:tms=tms -A jtag=bitstrings-tdi`: master prints `IR TDI: 01101 (0xd), 5 bits` for a 4-bit scan, and `DR TDI: 101010101 (0x155), 9 bits` and `101001011 (0x14b), 9 bits` for two 8-bit scans of 0xa5 | `$P/jtag/0001-jtag-Do-not-take-a-bit-on-the-edge-that-leaves-EXIT1.patch` |
| `edid.md` (1) | Green and white chromaticity lose their two low bits | confirmed | `sigrok-cli -i $P/edid/edid_block0.sr -P i2c:scl=scl:sda=sda,edid -A edid \| grep Chrom`: master prints `green: X 0.297, Y 0.598`, `white: X 0.312, Y 0.328` for sRGB (307, 614) and (320, 337) of 1024; patched: `X 0.300, Y 0.600`, `X 0.312, Y 0.329` | `$P/edid/0001-edid-Fix-the-low-bits-of-the-green-and-white-chromat.patch` |
| `edid.md` (2) | A 256-byte read in one transfer raises IndexError | confirmed | `sigrok-cli -i $P/edid/edid_256.sr -P i2c:scl=scl:sda=sda,edid -A edid`: master prints `IndexError: Calling edid-1 decode() failed: list index out of range` at `v = cache[self.cnt - 1]` (pd.py line 235) on byte 129, nothing after it, exit 0; patched decodes the CEA block | `$P/edid/0002-edid-Do-not-crash-when-one-read-continues-past-the-b.patch` |
| `sdcard_spi.md` | CMD55 then CMD0 raises AttributeError | confirmed, and the defect is wider than the draft says | `sigrok-cli -i $P/sdcard_spi/sdcard_spi_cmd55_cmd0.sr -P spi:clk=clk:mosi=mosi:miso=miso:cs=cs,sdcard_spi -A sdcard_spi=commands-replies` gives `no attribute 'handle_acmd0'`. The same with `sdcard_spi_cmd55_acmd51.sr` gives `'handle_acmd999'`, and with `sdcard_spi_cmd41.sr` gives `'handle_cmd41'` | `$P/sdcard_spi/0001-sdcard_spi-Do-not-raise-on-commands-without-a-handle.patch` |
| `sigrok-cli-jsontrace.md` | JSON trace writes annotation text unescaped | confirmed (0.7.2 binary and master build; same code) | `sigrok-cli -i $P/sigrok-cli-jsontrace/uart_quote.sr -P uart:rx=rx:baudrate=100000:format=ascii -A uart=rx-data --protocol-decoder-jsontrace \| python3 -m json.tool`: `"name": """` and `"name": "\"`, `Expecting ',' delimiter: line 4 column 76` | `$P/sigrok-cli-jsontrace/0001-decode-escape-strings-in-the-JSON-trace-output.patch` (sigrok-cli) |
| `qi.md` (1) | "Checksum error" emitted in the packet-checksum-ok class | confirmed | `sigrok-cli -i $P/qi/qi_checksum.sr -P qi:qi=qi -A qi=packet-checksum-err` prints nothing on master. `-A qi=packet-checksum-ok` prints both `Checksum OK` and `Checksum error` | `$P/qi/0001-qi-Put-checksum-errors-in-the-packet-checksum-err-cl.patch` |
| `qi.md` (2) | Packets with an even number of bytes vanish | confirmed | `sigrok-cli -i $P/qi/qi_srq_then_ce.sr -P qi:qi=qi -A qi=packets` shows only the Control Error; `-A qi=byte-data` shows `20 05 00` and no checksum byte 25h. Patched: `Unknown` + `Checksum OK` for the SRQ, then the CE | `$P/qi/0003-qi-Decode-packets-with-an-even-number-of-bytes.patch` |
| `qi.md` (3) | Power Control Hold-off (06h) raises TypeError | confirmed | `sigrok-cli -i $P/qi/qi_pch.sr -P qi:qi=qi -A qi=packets`: `TypeError: Decoder.putp() takes 2 positional arguments but 3 were given` | `$P/qi/0002-qi-Fix-exceptions-on-Power-Control-Hold-off-and-Exte.patch` |
| `qi.md` (4) | Extended Identification (81h) raises TypeError (hidden by (2)) | confirmed | `sigrok-cli -i $P/qi/qi_xid_trailing_edge.sr -P qi:qi=qi -A qi=packets`, a capture with one edge added so that (2) does not hide it: `TypeError: ... format argument: %x requires an integer, not list` | `$P/qi/0002-qi-Fix-exceptions-on-Power-Control-Hold-off-and-Exte.patch` |
| `avr_isp.md` | A vendor code other than 1Eh/00h raises KeyError | confirmed | `sigrok-cli -i $P/avr_isp/avr_isp_sig_ff.sr -P spi:clk=clk:mosi=mosi:miso=miso:cs=reset,avr_isp -A avr_isp`: `KeyError: 255`. `avr_isp_sig_7f.sr` (well-formed echo) gives `KeyError: 127` | `$P/avr_isp/0001-avr_isp-Do-not-crash-on-an-unknown-vendor-code.patch` |
| `ltc26x7.md` (1) | A write to an I2C address 00h–0Fh (general call included) hangs sigrok-cli | confirmed | `perl -e 'alarm 10; exec @ARGV' sigrok-cli -i $P/ltc26x7/ltc26x7_general_call.sr -P i2c:scl=scl:sda=sda,ltc26x7 -A ltc26x7; echo $?`: no output, `142` (killed by SIGALRM). The loop grows a list at about 6 million entries/s | `$P/ltc26x7/0001-ltc26x7-Do-not-hang-on-I2C-addresses-that-are-not-an.patch` |
| `ltc26x7.md` (2) | A reserved command code raises KeyError | confirmed | `sigrok-cli -i $P/ltc26x7/ltc26x7_reserved.sr -P i2c:scl=scl:sda=sda,ltc26x7 -A ltc26x7`: `srd: KeyError: Calling ltc26x7-1 decode() failed: 2`, then `... failed: 8` as the data bytes are read as commands | `$P/ltc26x7/0002-ltc26x7-Do-not-raise-on-reserved-command-and-address.patch` |
| `mlx90614.md` | The SMBus read word (write command, Sr, read) is never decoded | confirmed | `sigrok-cli -i $P/mlx90614/mlx90614_read_word.sr -P i2c:scl=scl:sda=sda,mlx90614 -A mlx90614 --protocol-decoder-samplenum`: nothing for the read word at 122-190 (301.16 K), then a bogus `294-402 mlx90614-1: Temperature: 1065.10 K` from the next transfer | `$P/mlx90614/0001-mlx90614-Decode-the-SMBus-read-word.patch` |
| `jtag_ejtag.md` | Each DR scan is decoded under the next instruction, at the next UPDATE-DR; the last scan is never decoded | confirmed | `sigrok-cli -i $P/jtag_ejtag/ejtag_three_scans.sr -P jtag:tdi=tdi:tdo=tdo:tck=tck:tms=tms,jtag_ejtag -A jtag_ejtag --protocol-decoder-samplenum`: the IDCODE scan at 44-108 is labelled `CONTROL`, the CONTROL scan at 140-204 `ADDRESS`, and the ADDRESS scan at 236-300 gets nothing | `$P/jtag_ejtag/0001-jtag_ejtag-Decode-each-DR-scan-under-its-own-instruc.patch` |
| `sdcard_sd.md` | CRC7 of a command is shown, never checked | not a decoder defect (a missing feature); the behaviour is as described | `sigrok-cli -i $P/sdcard_sd/sdcard_sd_cmd0_crc.sr -P sdcard_sd:cmd=cmd:clk=clk -A sdcard_sd=fields:commands`: two CMD0 tokens decode alike except `CRC: 0x4a` and `CRC: 0x4b`; no warning for either | none |
| `atsha204a.md` (1) | The CRC is shown, never checked | confirmed (a missing check; nothing shown is wrong) | `sigrok-cli -i $P/atsha204a/atsha204a_crc.sr -P i2c:scl=scl:sda=sda,atsha204a -A atsha204a`: frames with `CRC: 03 5D` (right) and `CRC: 02 5D` (wrong) decode alike, no warning | `$P/atsha204a/0002-atsha204a-Check-the-CRC-of-commands-and-responses.patch` |
| `atsha204a.md` (2) | An unknown opcode (or zone) raises KeyError | confirmed | `sigrok-cli -i $P/atsha204a/atsha204a_opcode.sr -P i2c:scl=scl:sda=sda,atsha204a -A atsha204a`: `Count: 7`, `srd: KeyError: ... failed: 85`; `atsha204a_zone.sr`: `KeyError: ... failed: 3` | `$P/atsha204a/0001-atsha204a-Do-not-raise-on-unknown-opcodes-zones-word.patch` |
| `mcp230xx.md` | With IOCON.BANK = 1, IODIRB is at 0Bh instead of 10h | confirmed | `sigrok-cli -i $P/mcp230xx/mcp23017_bank1.sr -P i2c:scl=scl:sda=sda,mcp230xx:type=MCP23017 -A mcp230xx`: `Write IOCON: 80`, `Error: Register 16 not accessible` where the write to 10h (IODIRB) should be | `$P/mcp230xx/0001-mcp230xx-Fix-the-address-of-IODIRB-with-IOCON.BANK-1.patch` |
| `adxl345.md` (1) | An axis value is built from another axis's low byte, read in another transaction | confirmed | `sigrok-cli -i $P/adxl345/adxl345_x0_then_y1.sr -P spi:clk=clk:mosi=mosi:miso=miso:cs=cs:cpol=1:cpha=1,adxl345 -A adxl345=reg-data`: DATAX0 = 34h, then DATAY1 = 56h gives `Y: 0x5634` | `$P/adxl345/0001-adxl345-Only-combine-an-axis-value-from-its-own-low-.patch` |
| `adxl345.md` (2) | "... or of the same axis in an earlier transaction" | not a decoder defect | sigrok-dumps' `adxl345_registers.sr` reads DATAX0 and DATAX1 in separate transactions, and its expected output combines them (`X: 0xFFD1`): a valid single-byte read sequence | none (the patch keeps it) |
| `rtc8564.md` (1) | A register past 0Fh raises AttributeError | confirmed | `sigrok-cli -i $P/rtc8564/rtc8564_past_0f.sr -P i2c:scl=scl:sda=sda,rtc8564 -A rtc8564=regs:date-time`: `Write register 10: 00`, `AttributeError: 'Decoder' object has no attribute 'handle_reg_0x10'` | `$P/rtc8564/0001-rtc8564-Do-not-raise-on-registers-above-0x0f.patch` |
| `rtc8564.md` (2) | Other devices' traffic is decoded as the RTC | confirmed | `sigrok-cli -i $P/rtc8564/rtc8564_other_device.sr -P i2c:scl=scl:sda=sda,rtc8564 -A rtc8564=regs:date-time`: a write to another slave shows `Write register 02: 59`, `Write date/time: -1.-1.-1 -1:-1:59` | `$P/rtc8564/0002-rtc8564-Only-decode-transfers-to-the-RTC-s-slave-add.patch` |
| `output-logic.md` | pca9571 and tca6408a from master do not start on the 0.5.3 library | not a decoder defect (master decoders on a release library; master's own library makes it moot) | `sigrok-cli -i $P/output-logic/expander_writes.sr -P i2c:scl=scl:sda=sda,pca9571 -A pca9571; echo $?`: `AttributeError: module 'sigrokdecode' has no attribute 'OUTPUT_LOGIC'`, `Failed to start decode session.`, `1` (tca6408a the same). Without `SIGROKDECODE_DIR`, the 0.5.3 release's own decoders print `Outputs set: A5`, `Outputs set: 3C` | none |
| `jtag_stm32.md` | ABORT is decoded from TDO, DAPABORT is taken from the wrong bit, and the reserved-bits warning always fires | confirmed | `sigrok-cli -i $P/jtag_stm32/stm32_abort.sr -P jtag:tdi=tdi:tdo=tdo:tck=tck:tms=tms,jtag_stm32 -A jtag_stm32=commands:warnings`: for an ABORT scan of DAPABORT = 1 on TDI, `DAPABORT = 0: No DAP abort generated`, `WARNING: DAPABORT[31:1] reserved!` | `$P/jtag_stm32/0001-jtag_stm32-Decode-ABORT-from-TDI-and-take-DAPABORT-f.patch` |
| `arm_etmv3.md` (1) | A one-byte branch keeps bit 6 of the old address | confirmed | `sigrok-cli -i $P/arm_etmv3/etmv3_branches.sr -P uart:rx=swo:baudrate=100000,arm_etmv3 -A arm_etmv3=flow`: packet `05` to 0x20000104 after 0x20000144 shows `Branch to 0x20000144` | `$P/arm_etmv3/0001-arm_etmv3-Do-not-keep-bit-6-of-the-old-address-on-a-.patch` |
| `arm_etmv3.md` (2) | The exception number is read from the wrong bits | confirmed | same command: exception 0x011 (bytes `82 01`) shows `Branch to 0x20000104, exception IRQ1`; patched: `Reset` | `$P/arm_etmv3/0002-arm_etmv3-Take-Exception-8-4-from-bits-4-0-of-except.patch` |
| `ds1307.md` (1) | A pointer-only write is shown as a date/time write with -1 fields | confirmed | `sigrok-cli -i $P/ds1307/ds1307_pointer_read.sr -P i2c:scl=scl:sda=sda,ds1307 -A ds1307=date_time --protocol-decoder-samplenum`: `7-84 ds1307-1: Written date/time: Friday, -1.-1.  -1 -1:-1:-1` | `$P/ds1307/0001-ds1307-Decode-reads-that-start-at-the-stored-registe.patch` |
| `ds1307.md` (2) | The read after it is lost | confirmed | same command: nothing for the read at 107-400 (Thursday 24.12.2026 13:07:42); the next write's annotation starts at 107 (`107-752 ... Written date/time: Friday, 25.12.2026 08:00:00`) | same patch |
| `rfm12.md` (1) | Frequency Setting (Axxxh) raises IndexError | confirmed | `sigrok-cli -i $P/rfm12/rfm12_frequency.sr -P spi:clk=clk:mosi=mosi:miso=miso:cs=cs,rfm12 -A rfm12`: `IndexError: Calling rfm12-1 decode() failed: list index out of range`; in `rfm12_init.sr` every later command is then misread (`Unknown command: d4 ca`) | `$P/rfm12/0001-rfm12-Fix-the-Frequency-Setting-command.patch` |
| `rfm12.md` (2) | Synchron Pattern (CExxh) raises NameError | confirmed | `sigrok-cli -i $P/rfm12/rfm12_synchron.sr -P spi:clk=clk:mosi=mosi:miso=miso:cs=cs,rfm12 -A rfm12`: `NameError: name 'pattern' is not defined`; patched: `Pattern: 0x2DD4` | `$P/rfm12/0002-rfm12-Fix-the-Synchron-Pattern-command.patch` |
| `nrf905.md` (1) | A payload, address or CHANNEL_CONFIG frame with no data byte raises IndexError | confirmed | `sigrok-cli -i $P/nrf905/nrf905_empty_payload.sr -P spi:clk=clk:mosi=mosi:miso=miso:cs=cs,nrf905 -A nrf905`: `IndexError: ... list index out of range` (`nrf905_empty_cc.sr` the same) | `$P/nrf905/0002-nrf905-Do-not-raise-on-commands-without-data-bytes.patch` |
| `nrf905.md` (2) | Configuration byte 3 is labelled RW_PW | confirmed | `sigrok-cli -i $P/nrf905/nrf905_rx_pw.sr -P spi:clk=clk:mosi=mosi:miso=miso:cs=cs,nrf905 -A nrf905`: `CFG_REG[0x3] -> RW_PW (RX payload width) = 32` | `$P/nrf905/0003-nrf905-Fix-the-name-of-RX_PW.patch` |
| `nrf905.md` (3, not in the draft) | Every CHANNEL_CONFIG with its data byte raises TypeError | confirmed | `sigrok-cli -i $P/nrf905/nrf905_cc.sr -P spi:clk=clk:mosi=mosi:miso=miso:cs=cs,nrf905 -A nrf905`: `TypeError: unsupported operand type(s) for +: 'int' and 'tuple'` | `$P/nrf905/0001-nrf905-Fix-CHANNEL_CONFIG-decoding.patch` |
| `ssi32.md` (1) | Without MISO every message raises TypeError | confirmed | `sigrok-cli -i $P/ssi32/ssi32_mosi_only.sr -P spi:clk=clk:mosi=mosi:cs=cs,ssi32 -A ssi32`: `TypeError: '>' not supported between instances of 'NoneType' and 'int'` | `$P/ssi32/0002-ssi32-Decode-the-TX-direction-when-MISO-is-not-conne.patch` |
| `ssi32.md` (2) | A SIZE above msgsize - 4 raises IndexError | confirmed | `sigrok-cli -i $P/ssi32/ssi32_size61.sr -P spi:clk=clk:mosi=mosi:miso=miso:cs=cs,ssi32 -A ssi32`: `IndexError: Calling ssi32-1 decode() failed: list index out of range` | `$P/ssi32/0001-ssi32-Do-not-raise-on-a-SIZE-that-does-not-fit-the-m.patch` |
| `xfp.md` (1) | A non-zero AUX alarm/warning threshold raises TypeError | confirmed | `sigrok-cli -i $P/xfp/xfp_aux_set.sr -P i2c:scl=scl:sda=sda,xfp -A xfp`: `TypeError: ... format argument: %d requires a real number, not str`, then later fields from the wrong bytes (`VPS: 4600` for bytes 01 02) | `$P/xfp/0001-xfp-Fix-the-TypeError-on-non-zero-AUX-alarm-warning-.patch` |
| `xfp.md` (2, not in the draft) | Every alarm/warning threshold annotation starts one byte early | confirmed | `sigrok-cli -i $P/xfp/xfp_aux_zero.sr -P i2c:scl=scl:sda=sda,xfp -A xfp=field-name-and-val --protocol-decoder-samplenum`: `162-230 xfp-1: Temp high alarm: 70.0 C` covers bytes 01h–02h; patched `198-266` (02h–03h) | `$P/xfp/0002-xfp-Fix-the-sample-range-of-alarm-warning-thresholds.patch` |
| `ds2408.md` | The first byte after Channel Access Read (F5h) and Reset Activity Latches (C3h) is dropped | confirmed | `sigrok-cli -i $P/ds2408/ds2408_car_ral.sr -P onewire_link:owr=owr,onewire_network,ds2408 -A onewire_network,ds2408`: onewire_network shows `Data: 0x5a` after F5h, but ds2408 goes from `Channel Access Read (0xf5)` to the second sample; two `Data: 0xaa` after C3h give one `Success` | `$P/ds2408/0001-ds2408-Show-the-first-byte-after-Channel-Access-Read.patch` |
| `pjon-truncated-frame.md` | A frame shorter than its LENGTH is shown as a valid relation, no warning | confirmed | `sigrok-cli -i $P/pjon-truncated-frame/pjon_truncated.sr -P pjdl:data=line:mode=1,pjon -A pjon`: `LENGTH 9 (PAYLOAD 3)`, ..., `RX 17 - TX 5`, no warning; patched adds `frame shorter than its LENGTH (6 of 9 bytes)` | `$P/pjon-truncated-frame/0001-pjon-Warn-when-a-frame-ends-before-its-declared-leng.patch` |
| `ltc242x.md` | The 0- code (SIG = 0, EXR = 0, code 0) is shown as -3.000003 V | behaviour reproduced; whether it is a defect is unverified for FACTS (data sheet Table 2 not fetched) | `sigrok-cli -i $P/ltc242x/ltc242x_zero.sr -P spi:clk=clk:miso=miso:cs=cs,ltc242x -A ltc242x`: `0.750001V`, `0.000000V`, `-3.000003V`, `-0.000001V` (half scale, 0+, the word in question, -1 LSB) | none |
| `am230x.md` | A frame broken in its bits leaves partial results, no warning | confirmed (a missing warning; what is shown is right) | `sigrok-cli -i $P/am230x/am230x_bad_bit.sr -P am230x:sda=sda -A am230x=bytes:results`: `Byte: 0x02`, `Byte: 0x58`, `Humidity: 60.0 %`, then nothing; patched adds `Invalid bit high timing, frame dropped after 18 of 40 bits` | `$P/am230x/0001-am230x-Warn-when-a-frame-breaks-off-after-its-respon.patch` |
| `pan1321.md` | A comma in AT+JSDA data raises ValueError | confirmed, and wider than the draft says | `sigrok-cli -i $P/pan1321/pan1321_jsda_comma.sr -P uart:tx=tx:rx=rx:baudrate=115200,pan1321 -A pan1321`: `ValueError: too many values to unpack (expected 2, got 3)` on `AT+JSDA=005,ab,cd`, then `(expected 2, got 4)` on the valid `AT+JSDA=002,hi` that follows | `$P/pan1321/0001-pan1321-Fix-the-ValueError-on-AT-JSDA-data-which-con.patch` |
| `enc28j60.md` | Unimplemented registers (shown as an em dash) never warn | confirmed | `sigrok-cli -i $P/enc28j60/enc28j60_unimplemented.sr -P spi:clk=clk:mosi=mosi:miso=miso:cs=cs,enc28j60 -A enc28j60`: `Reg —` with no warning; only the `Reserved` registers warn (2 warnings for 4 invalid registers; patched: 4) | `$P/enc28j60/0001-enc28j60-Warn-on-accesses-to-unimplemented-registers.patch` |
| (observation) cjtag | A scan through Pause-DR gains a bit, as in jtag | confirmed | `sigrok-cli -i $P/cjtag/cjtag_oscan1_pause.sr -P cjtag:tckc=tckc:tmsc=tmsc -A cjtag=bitstrings-tdi`: `DR TDI: 10100101 (0xa5), 8 bits`, then `DR TDI: 101010101 (0x155), 9 bits` for the same scan through Pause-DR | `$P/cjtag/0001-cjtag-Do-not-take-a-bit-on-the-edge-that-leaves-EXIT.patch` |
| (observation) JSON trace | A newline in an annotation text makes the JSON trace invalid | confirmed (0.7.2 binary and master build, byte-identical output) | `sigrok-cli -i $P/sigrok-cli-jsontrace/newline_mxc6225xu.sr -P i2c:scl=scl:sda=sda,mxc6225xu -A mxc6225xu --protocol-decoder-jsontrace \| python3 -m json.tool`: `Invalid control character at: line 6 column 129 (char 498)`; the patched build writes `\n` and the text reads back exactly | the sigrok-cli patch above |

## Notes per draft

**jtag.md.** The claim and its explanation are right. Two points are missing.
- The same extra bit appears when a scan pauses before its first bit
  (Capture → Exit1 → Pause → Exit2 → Shift); our capture's fourth scan shows
  it (0x14b, 9 bits).
- The draft's fix ("collect on SHIFT-* only, and on the edge that leaves
  SHIFT-* for EXIT1-*") is redundant: that edge's old state is SHIFT-*. It
  also omits that the Exit1 edge must still close the last bit's annotation.
  The patch does both and keeps all existing jtag, jtag_stm32 and jtag_ejtag
  tests passing.

The GitHub mirror has an open PR, #138 (2026-09-16, "jtag: fix decoding
bug"). It only fixes the pause-before-first-bit case: on our capture it
still prints 5 and 9 bits for the other two scans. `decoders/cjtag/pd.py`
contains the same collection code (`EXIT1-` and `bits_tdi[1:]`). We did not
test cjtag.

**edid.md.**
- Finding 1 is right as stated. The draft does not say that sigrok-test's
  expected outputs for its three real monitors (`tv`, `lcd`,
  `acer_al711_on_dp_dm_hdmi_vga`) contain the wrong values. The patch fails
  them, so the sigrok-test patch updates those three files (only the green
  and white lines change).
- Finding 2 is right, including line 235 and exit 0. The draft suggests
  treating the next bytes as extension 1 "when byte 7Eh is non-zero". The
  patch does it regardless of 7Eh, because a sequential read continues at
  offset 128 either way, like the decoder's own offset-128 path.
- The 10-bit layout (bits 7:6, 5:4, 3:2, 1:0 of 19h/1Ah) is taken from the
  decoder's own red and blue code. The VESA standard was not fetched this
  session, so for FACTS.md the layout is unverified.

**sdcard_spi.md.** Confirmed. The draft understates the scope.
- It is not only the handled indices: every ACMD except 41 raises. Indices
  without a handler look up `handle_acmd999`, so ACMD51, ACMD13 and ACMD23
  all fail. CMD41 sent without CMD55 raises too (`handle_cmd41`).
- The draft's fix would still raise, because `decode()` would look up
  `handle_acmd999`. The patch routes such commands to the generic path and
  calls `handle_cmd999` for ACMDs too. It also puts the generic ACMD
  annotation in its `acmdN` class (it was in `cmdN`).
- The decoder does not "stop": it raises again on every later byte.
- Line 493 and the error text are right; the "Did you mean" part depends on
  the Python version.
- Mirror PR #102 (open since 2023) rewrites this decoder. It is not merged.

**sigrok-cli-jsontrace.md.** Confirmed. In `decode.c` on master the
unescaped prints are lines 715 and 726 (`"tid", row_text`) and lines 717 and
728 (`"name", pda->ann_text[0]`). `"pid"` (lines 713 and 724) is unescaped
too, but decoder ids are safe. The function is identical to the
sigrok-cli-0.7.2 tag's. We showed the defect with the `uart` decoder
(`format=ascii`, bytes `"` and `\`) rather than the draft's decoders. We
did not run the draft's newline case, but `decoders/mxc6225xu/pd.py` lines
103 to 121 build texts that end in `\n`. The patch adds
`jsontrace_print_string()`. A standalone test of it gives a string that
Python's `json` parses back to the original text, including `\n`, `\t`,
`\x01` and UTF-8. sigrok-test does not cover sigrok-cli, so the test case is
the capture plus `uart_quote.unpatched.json` and `uart_quote.patched.json`.

**qi.md.** All four confirmed.
- The XID error text differs by Python version. Python 3.15 prints
  "format argument: %x requires an integer, not list", not the draft's
  wording.
- The even-length argument holds from the decoder's own framing. Each byte
  is 11 bits with odd parity, so it has an odd number of transitions, and
  the preamble has an even number. So the line is back at idle after an
  even number of bytes. This rests on the assumption that the demodulated
  line returns to its idle level after a packet. The Qi specification was
  not fetched this session (unverified for FACTS.md).
- The patch waits at most 0.75 bit times after the middle edge of the last
  stop bit. That is the draft's "1.25 bit times" counted from the start of
  the stop bit.
- `qi_xid_trailing_edge.sr` has an unphysical extra edge, used only to show
  the XID formatting error on master.
- Both real Qi captures in sigrok-dumps decode the same with all three
  patches.

**avr_isp.md.** Confirmed. The decoder does not stop after the KeyError: it
raises again on every later byte (17 times in `avr_isp_scan.sr`), and the
good signature read that follows is never decoded. The patch prints
`Unknown` (capitalised) rather than the draft's `unknown`. The draft's date
for `pd.py` (2024-02-27, `c600ee7`) is the commit date; `decoders/avr_isp/`
changed later (`7498f1a`, parts.py only; authored 2024-03-05, committed
2024-09-30).

Four existing sigrok-test avr_isp tests already fail on master, with or
without this patch. Their expected outputs say `ATmega88` where the decoder
now prints `ATmega88(A)`, and `atmega328p_scan.output` lacks the
`Device: Atmel ATmega328P` line. This is a stale sigrok-test, not this bug.

**ltc26x7.md.** Both findings hold.
- **Scope of the hang:** any address whose bits 6:4 are 0 packs to a negative value, and `convert_ternary_str` never ends. So 08h hangs as well as the general call, and "00h to 0Fh" is right.
- **Fix:** the draft's `(data & 0x70) == 0` is incomplete. The patch rejects any packed value outside 0–26 and returns to IDLE for addresses that are not an LTC26x7's.
- **Timeout:** the hang allocates memory fast, so it was shown with `alarm 10` rather than 60. In `unpatched-vs-patched.diff` the unpatched runtc is marked as killed after 10 s.
- **External facts:** that "reserved" means "should not be used" comes from the LTC2607 data sheet, which was not fetched (unverified for FACTS). The patch does not depend on it.
- **Tests:** the three existing ltc2607 tests pass patched.

**mlx90614.md.** Confirmed, and worse than the draft says: the decoder is left waiting, and the next transfer is decoded as a bogus temperature (1065.10 K).
- **Overstated:** "no MLX90614 transaction contains" the write form. sigrok-dumps' real Melexis capture `melexis_mlx90614_5s_24deg.sr` has R/W = 0 after the repeated START (checked in the raw samples).
- **Fix:** the patch accepts both forms, and the existing 5 s, 60 s and 3600 s outputs are unchanged.
- **Not done:** the PEC is not checked.
- **External facts:** the SMBus read-word form is FACTS_PROTOCOLS UP13 (status verified; not refetched).

**jtag_ejtag.md.** The claim, its cause and its minimal fix are right; the patch is that fix.
- **Existing test:** the `ejtag_sigrok` expected output already encodes the lag (e.g. `DATA` under the ADDRESS instruction). With the fix about 2,300 lines of it change, so `sigrok-test-0002-...` is 415 kB.
- **Separate patches:** that update is kept apart from `sigrok-test-0001`, which adds the new test.
- **Combined with jtag:** with the jtag Pause patch applied as well, the ejtag and olimex tests pass.
- **PR overlap:** none.

**sdcard_sd.md.** The behaviour is as the draft says, but it is a missing feature, not a defect.
- **Why not a defect:** the decoder never claims to check the CRC and has no warning class. sdcard_spi carries `# TODO: Check CRC7.`
- **No patch.** No CRC7 exists anywhere in libsigrokdecode (common/ included) to cite.
- **Polynomial check:** run over the CRC fields of sigrok-test's real-card expected outputs, x^7 + x^3 + 1 reproduces 28 of 32 tokens. All imx6_quad and unknown_card tokens match; all 4 r-car-h2_cmd23_cmd18 tokens do not, for an unexplained reason.
- **Before adding a check:** that mismatch would need to be understood first. The polynomial is unverified for FACTS.

**atsha204a.md.** Both findings hold.
- **CRC check:** the CRC-16 the patch adds (polynomial 8005h, initial value 0, LSB first, low byte first) matches all 39 command and response blocks of sigrok-dumps' real `atsha204a_snippet.sr`. That is internal evidence; the KT31 rows were not refetched, so it is unverified for FACTS.
- **Understated:** after the KeyError, `self.bytes` is never cleared, and the next command merges into it (`Invalid frame length: Got 15, expecting 7`).
- **Patch scope:** the patch also stops the word-address and status lookups from raising.
- **Tests:** the existing atsha204a and atecc508a tests pass.

**mcp230xx.md.** Exact.
- **Two sources for the fix:** the Table 3-4 addresses (DS20001952C) were not fetched, so they are unverified for FACTS. The fix also follows from the decoder's own table: with BANK = 1, port B starts at 16 and needs 11 slots.
- **Seen, not patched:** on an inaccessible register the handler still sets `self.iocon = data`.
- **Tests:** sigrok-test had no mcp230xx test; the patch creates `decoder/test/mcp230xx/`.

**adxl345.md.** The first finding holds.
- **The draft's fix regresses:** clearing the low byte when CS rises breaks the existing `adxl345_registers` test. That test reads DATAX0 and DATAX1 in separate transactions and expects them combined.
- **The patch instead:** it combines only when the high byte of the same axis is the next register accessed.
- **Overstated:** the draft's "same axis in an earlier transaction" is not a defect (row 2).
- **Seen, not patched:** the combined value's short text is `str(data << 8)`.
- **External facts:** the ADXL345 data sheet was not fetched (unverified for FACTS); the decoder's register names say the same thing.

**rtc8564.md.** Both findings hold.
- **Patch 1:** it stops the crash and shows the register without a field decode. It does not add the 0Fh → 00h address wrap the draft asks for, because that fact (Epson application manual §13.6.4) was not fetched (unverified for FACTS).
- **Patch 2:** it decodes only slave 51h.
- **Seen, not patched:** reads are put in the `reg-write` class, and the read and write date/time annotations sit in each other's classes.
- **Tests:** the existing `rtc_epson_8564je_snippet` test passes.

**output-logic.md.** The behaviour is real, but it is not a decoder defect, and the draft is wrong that sigrok-cli exits 0: it exits 1.
- **Master's library makes it moot.** It provides `OUTPUT_LOGIC` (`module_sigrokdecode.c:66`, `libsigrokdecode.h:136`, `type_decoder.c:40` and `:516`), `get_logic_output_channels` (`decoder.c:636`, `:646`) and the flushing (`instance.c:1250-1251`).
- **No release has it.** The commits that added it (`ddcde18`, `cc78030`, `f22b1c7`, 2019-06) are not ancestors of the `libsigrokdecode-0.5.3` tag. The 0.5.3 release's own pca9571 and tca6408a decode the same capture.
- **No patch.** Decoders and library ship together from one repository, so the fault is running master decoders on a release library. A decoder-side `hasattr` fallback would only hide that mismatch.

**jtag_stm32.md.** All three points are right, and the patch is the draft's fix.
- **The fix:** ABORT is decoded on TDI, DATA is `bits[:-3]`, DAPABORT is `data[-1]`, and DATA[31:1] is compared with 31 zeros.
- **External facts:** the ABORT layout is FACTS_PROTOCOLS UP4 (verified; not refetched). OpenOCD's `adi_v5_jtag.c`, fetched this session, writes 1 to ABORT with instruction F8h. That agrees with UP4 but is not yet a FACTS row.
- **Tests:** the olimex tests are unchanged.

**arm_etmv3.md.** Both findings hold, and the patches are the draft's fixes.
- **Misstated mechanism in finding 2:** `(excv >> 7) & 0x1F0` reads `excv` bits 15:11. Those are byte-1 bits 4–6 (Exception[8], Hyp and a zero bit), placed at Exception[6:4], plus `excv` bits 14–15 if a third byte is present. Exception[7:4] is dropped and Hyp is folded in.
- **Test value:** exception 0x011 was used so as to stay off the name table, which the draft says differs from Table 7-11 from 0x012 up. That question was not checked.
- **External facts:** FACTS_PROTOCOLS UP12 (verified; not refetched).
- **Tests:** `stm32f105_etmv3` is unchanged.

**ds1307.md.** Exact, with one addition: the next real write's annotation starts at the start of the skipped read (sample 107).
- **When `-1` appears:** the `-1` fields appear only when the pointer-only write is the first transfer. After a real write, the spurious line shows stale values instead.
- **Remaining limitation:** a read with no pointer write earlier in the capture is still skipped, because the pointer is unknown.
- **External facts:** UP11 (verified; not refetched).
- **PR overlap and tests:** mirror PR #10 (closed 2019) is unrelated. The existing tests are unchanged.

**rfm12.md.** Both findings hold.
- **Understated:** after the IndexError the two-byte buffer is never cleared, so every later command is decoded from the wrong pair of bytes.
- **The Synchron Pattern fix:** it also reads the sp bit the other way. The decoder's own FIFO handler treats bit 3 set as "one byte", and the pattern handler did the opposite. The data sheet is unverified for FACTS.
- **Tests:** the existing rfm12 test is unaffected.

**nrf905.md.** Both findings hold, and the draft missed a worse one.
- **Missed by the draft:** `handle_CC()` adds a (value, ss, es) tuple to an int, so every CHANNEL_CONFIG with data raises (row 3).
- **Understated:** after the IndexError the frame's bytes are not cleared.
- **External facts:** the name RX_PW rests on the decoder's own "(RX payload width)" text; the data sheet is unverified for FACTS.
- **Existing test:** sigrok-test's `nrf905_operation.output` contains RW_PW, so it fails unpatched and the sigrok-test patch updates it.

**ssi32.md.** Both findings hold.
- **Not in the draft:** the ACK path raises without MISO too.
- **Overstated:** "stops the decoder for the rest of the capture" holds only without CS#; a CS# edge resets the buffer.
- **The patch:** it shows the data that fits and marks the message `(SIZE exceeds the message size)`.
- **Tests:** the existing tests are unchanged.

**xfp.md.** Confirmed, with two corrections.
- **Decoding goes on:** the draft says nothing after the TypeError is decoded. In fact the buffer is not cleared, and later fields are read from the wrong bytes.
- **Second defect (patch 0002):** `alarm_warnings()` uses a `cnt_idx` one less than `ad_readout()`, so every threshold annotation starts one byte early.
- **Existing test:** patch 0002 moves 26 sample ranges in the existing real-capture `xfp.output`, ranges only, and the sigrok-test patch updates them.

**ds2408.md.** Accurate about the decoder: `if 2 == len(self.bytes): self.ss = ss` puts no annotation for the byte after F5h or C3h.
- **External facts:** the draft's data sheet quotes were not fetched (unverified for FACTS); the decoder's own code shows the dropped byte.
- **Tests:** the upstream ds2408 dumps are analog only, so this is the decoder's first test.
- **PR overlap:** mirror PRs #11 and #12 (closed) do not fix it.

**pjon-truncated-frame.md.** Accurate.
- **Patch scope:** the patch warns once the LENGTH byte has arrived. A frame cut before that still gets no warning, nor does the FRAME_DATA-without-FRAME_INIT case in the decoder's own TODO.
- **PR overlap:** mirror PR #54 (open since 2020) rewrites pjdl and pjon; it has no truncation warning.
- **Tests:** the existing incomplete-frame capture decodes the same patched.

**ltc242x.md.** The behaviour is reproduced, and its arithmetic is plain: the decoder computes `-(2**21 - (data & 0x3FFFFF))`, giving -2·VREF for SIG = 0, EXR = 0, code 0.
- **Defect or not, unsettled:** that depends on the data sheet's Table 2 ("0+/0-"). The fetch from analog.com timed out, so the finding stays unverified for FACTS.
- **No patch** until that table is read.

**am230x.md.** Accurate.
- **What kind of defect:** a missing warning, not wrong values.
- **The patch:** it adds a warning class that says how many of the 40 bits arrived.
- **Still silent:** breaks before the bit phase still reset without a warning.
- **Tests:** all 8 existing tests pass.

**pan1321.md.** Confirmed, but the ValueError does not stop the decoder: RX replies still decode.
- **Wider than the draft:** the TX buffer is never cleared, so every later host command fails too (`got 4` on a valid one).
- **The patch:** it splits at the first comma only, and returns after the "invalid length" warning, where `int(l)` raised a second ValueError.
- **Tests:** the three existing tests pass.

**enc28j60.md.** Exact.
- **The cause:** lists.py marks unimplemented registers with 16 em dashes and no hyphen.
- **The patch:** it compares with `'\u2014'`.
- **Tests:** the existing test is unchanged.

**Observation (not a draft): cjtag.** cjtag has the same Pause defect.
- **4-wire capture:** cjtag cannot take one. It has only `tckc` and `tmsc`. Fed `jtag_pause.sr` in FOUR_WIRE mode it crashes on the first UPDATE: `-P cjtag:tckc=tck:tmsc=tms` gives `ValueError: invalid literal for int() with base 2: '0b0NoneNoneNoneNoneNone'`. That is a separate defect, not patched.
- **OScan1 capture:** written for this check. Its escape and OAC follow `cjtag/pd.py` itself; IEEE 1149.7 was not fetched, so that is unverified for FACTS. It shows 8 bits, then 9 for the scan through Pause-DR.
- **The patch:** it ports the jtag fix. The two real `jtag/cjtag/*_snippet.sr` captures give byte-identical annotation and python output unpatched and patched (run through runtc, not pdtest).

**Observation (not a draft): JSON trace newline case.**
- **Unpatched:** in mxc6225xu's STATUS annotation, the five `\n` are written raw inside the JSON string, by the 0.7.2 binary and the master build alike.
- **Patched:** the build writes `\n`, and Python's `json` reads back the text exactly.
- **Files:** `newline_make_capture.py`, `newline_mxc6225xu.{vcd,sr,unpatched.json,patched.json}` and `newline_unpatched-vs-patched.diff`.
