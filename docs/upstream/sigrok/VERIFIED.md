# sigrok drafts: independent verification

Checked by a QA session on 2026-12-24, independently of the firmware session
that wrote the drafts. Each draft `.md` was read only for its claim; none of its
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
outputs to sigrok-test. All patches apply with `git am` to the commits
above. With them, all tests of jtag, jtag_stm32, jtag_ejtag, edid,
sdcard_spi, qi and avr_isp pass, new and old, except four old avr_isp
tests (see the avr_isp note). Without them, every new test fails.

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

The other 22 drafts: not yet checked.
