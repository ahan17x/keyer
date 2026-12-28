# Numbers: every figure the write-up states, with its reproducer

Drafted 2026-12-21 by the QA session. The competition write-up is written
from this file: a number goes into it only with a row here whose status is
**confirmed** on the commit being submitted.

**Sources read** (with `git show`, not from a working tree):

| Source | Branch, commit |
|---|---|
| `README.md`, `docs/info.md`, `docs/VERIFICATION.md`, `docs/SUBMISSION.md` | `origin/s3b` at 00a4941 (the hardware candidate) |
| `docs/PROTOCOLS.md` | `origin/fw` at bd02148 (the firmware branch) |

Reproducers were run on trees exported with `git archive` from the same two
commits (no checkout). CI runs cited are on `s3b`, `fw` or `master` and
were read with `gh run view --log` (grep only) on 2026-12-21.

**Status**

- **confirmed**: the reproducer was run today (or read from the log of a
  recent CI run, id given, on a commit whose relevant files equal the
  source's) and gives the stated value.
- **stale**: the reproducer gives a different value today (both given).
- **needs run**: a reproducer exists but is too long to run on this
  machine (full pytest, cocotb, formal, gds, mutation); listed in
  "Needs a cloud run".
- **no reproducer**: nothing in the repo computes the number (what would
  is said).

**Tally** (204 rows; 106 of them the per-protocol rows of 5.2; a row
whose parts differ counts under each status it has): 145 wholly
confirmed (106 per-protocol, 39 others); 32 stale in whole or in part;
12 needing a cloud run in whole or in part; 18 with no reproducer in
whole or in part. Nine disagreements between files (D1 to D9).

Not inventoried: section numbers, dates of entries, decision and bug ids,
run ids used only as references, and numbers that only define a standard
(e.g. "I2C 7-bit address") unless the doc claims the chip achieves them.
Pure recommendations to the board user (4.7 kOhm pull-ups, a 1.5 kOhm
pull-up on D-, a 3.3 V to 5 V shifter, the EEPROM at 0x50 in step 4) are
also left out.

**Common reproducers** (used by name in the tables)

- **R-W** (words): `python3 tools/keyerasm.py fw/NAME.s -o /dev/null` (60 MHz,
  the default `CLK_HZ`) and the same with `-D CLK_HZ=50000000`; the first
  line printed is `N words (P% of 512)`.
- **R-T** (judge tests): `python3 -m pytest --collect-only -q tools/judges/test_judge_NAME.py`
  (collected items, parametrisations counted).
- **R-TIM** (static timing): `python3 tools/keyerasm.py fw/NAME.s --check-timing -o /dev/null [-D CLK_HZ=...]`.
- **R-PY**: `python3 -m pytest --collect-only -q FILES` (collection only).
- **CI-CHECK-s3b**: `check` run 50249006939 on s3b dba5226 (2026-12-18). It
  failed only on the cocotb count gate (hard-coded 100 against 102 tests,
  BUGS 131, fixed in 00a4941); every pytest, cocotb and formal step in it
  passed. `src/` and `formal/` are equal between dba5226 and 00a4941; the
  existing files under `fw/`, `tools/test_fw.py`, the models, the ISS and
  the assembler are unchanged (the merge only added files).
- **CI-TEST-s3b**: `test` run 50898529728 on s3b 00a4941 (today), green.
- **CI-SIGROK-s3b**: `sigrok` run 50898529605 on s3b 00a4941 (today), green.
- **CI-GDS-s3b**: `gds` run 50219179772 on s3b 3af22d1 (2026-12-18); `src/`,
  `info.yaml` and `macro/` are equal between 3af22d1 and 00a4941.
- **CI-PDN**: `pdn_check` run 50564372178, job `pdn_check (50219179772)`
  (for s3b's layout) and job `example`.

---

## 1. README.md (s3b 00a4941)

| # | Claim (short quote) | Where (all places) | Value stated | Reproducer | Value today | Status |
|---|---|---|---|---|---|---|
| R1 | "8x4 tiles" | README:6; SUBMISSION:13, 40 | 8x4 | `grep tiles info.yaml` | `tiles: "8x4"` | confirmed |
| R2 | "IHP 130 nm CMOS5L" | README:6; SUBMISSION:40-41 | CMOS5L | CI-GDS-s3b log (cells `sg13cmos5l_*`, flow `ttihp27a`) | sg13cmos5l | confirmed |
| R3 | "two-thread, 16-bit" CPU | README:8; info:9, 17-22; SUBMISSION:20, 27-29, 163 | 2 threads, 16 bits | `src/keyer_core.v:50` (`NTHREADS = 2`), `docs/isa.md:19` | 2 threads per tile, 16-bit; the chip has 3 tiles, so 6 threads (info:34) | confirmed (per tile; README and SUBMISSION never say "per tile") |
| R4 | "the chip's 24 pins" | README:11; info:10, 24; SUBMISSION:21, 34, 168 | 24 | `src/tt_um_ahan17x_keyer.v:15-21` (pins 0-23) | 24 numbered pins; 3 `ui` carry the host SPI and `uo[1:0]` MISO/IRQ, so 19 are free for firmware (8 `uio`, 5 `ui`, 6 `uo`) | confirmed (with that caveat) |
| R5 | protocols listed: UART, SPI, I2C, JTAG, SWD, PS/2, WS2812, LS USB, 10BASE-T | README:11; SUBMISSION:22-24, 164-165 | 9 | `ls fw/*.s \| wc -l`; PROTOCOLS.md | 123 `.s` files on s3b; PROTOCOLS lists 12 before the catalogue (CAN 2.0A among them, absent from README/SUBMISSION) + 45 tier 1 + 1 HID + 59 tier 2 passes | stale (understates; CAN missing) |
| R6 | protocol models: 11 listed | README:37; info:174-176; VERIFICATION:24; SUBMISSION:105-106 | 11 | none counts them | the list in README:37 has 11 names | no reproducer (a `grep -c '^class' tools/protomodels*.py` with a rule for what counts would be one) |
| R7 | `fw/` holds 12 named programs; `usb_ls_device.s` "(clock 48 MHz)", `eth_10bt_tx.s` "(clock 40 MHz)" | README:41 | 12 files; 48 MHz; 40 MHz | `ls fw/`; `grep 'equ CLK_HZ' fw/usb_ls_device.s fw/eth_10bt_tx.s` | 123 files; both default to `CLK_HZ` 60000000 (lines 123 and 125) | stale |

## 2. docs/info.md (s3b 00a4941)

| # | Claim (short quote) | Where (all places) | Value stated | Reproducer | Value today | Status |
|---|---|---|---|---|---|---|
| I1 | "98 instructions in one 16-bit format" | info:22; SUBMISSION:27-28 | 98 | `python3 tools/keyer_isa.py` | "98 instructions round-trip OK" | confirmed |
| I2 | "eight registers per thread" | info:22; SUBMISSION:27 | 8 | `docs/isa.md:19`; `src/keyer_core.v:188` (`regs[8*sr+kr]`) | 8 | confirmed |
| I3 | synchroniser "two clocks of latency, exactly" | info:24-25; SUBMISSION:34-35, 121-122; VERIFICATION:143 | 2 | `formal/pins.sby` | PASS in CI-CHECK-s3b | confirmed |
| I4 | program memory "512 words of 16 bits ... (one per tile)" | info:26 (and see D1) | 512 per tile | `src/config.json` `SYNTH_PARAMETERS` (`NCORES=3`, `MEM512=1`); `src/tt_um_ahan17x_keyer.v:28` | tile 0: 512 words; tiles 1 and 2: 256 (keyer-s0 tiles); 3 SRAM instances (CI-PDN log) | stale (true for tile 0 only) |
| I5 | 16-byte inbox and outbox per thread | info:26-27; SUBMISSION:38-39 | 16 | `src/keyer_fifo.v:10-11` (WIDTH 8, DEPTH 16); `src/keyer_tile.v:95-106` | 16 x 8 bits | confirmed |
| I6 | "The chip has three tiles" | info:34 | 3 | `src/config.json` `NCORES=3`; CI-PDN "3 SRAM instances (tile0..tile2)" | 3 | confirmed |
| I7 | front end "adds four SPI registers", then lists CORESEL 0x70, IRQSRC 0x71, OWN 0x72, MCID 0x73, PASS 0x74, LOOP 0x75 | info:38-49 | four, then six | `src/keyer_front.v:7-15` | six registers, 0x70 to 0x75 | confirmed addresses; "four" is internal wording (four plus the two of crossbar v2) |
| I8 | PASS "exactly two clocks of latency" | info:51-52 | 2 | `formal/xbar.sby` (N = 2, 3, 8); `test/test_xbar2.py` | xbar PASS in CI-CHECK-s3b; test_xbar2 passes in CI-TEST-s3b | confirmed |
| I9 | I2C master gives up after a stretch "beyond 25 ms", status 0xFF | info:76-77 | 25 ms; 0xFF | `fw/i2c_master.s:35,149`; `tools/test_fw.py::test_i2c_master_standard_mode_at_clk_hz` asserts 25 ms; `test_i2c_stuck_scl_times_out` | 25 ticks x 1 ms; 0xFF; tests passed in CI-CHECK-s3b | confirmed |
| I10 | capture: "373 entries next to the I2C firmware, 511 with no firmware" | info:83-84 | 373; 511 | R-W on `fw/i2c_master.s` (139) and the tile size (I4) | 512 - 139 = 373 on tile 0; on tiles 1-2 it is 256 - 139 = 117 (which is what info:289 uses); 511 not computed by anything | confirmed for tile 0 (373); 511 no reproducer |
| I11 | 16-bit capture entries `{delta[11:0], pins[3:0]}`, two-entry queue | info:82-87 | 12 + 4 bits; 2 | `formal/capture.sby` (C1-C11) | PASS in CI-CHECK-s3b | confirmed |
| I12 | LS USB "at 50 MHz (33 cycles a bit, 1% off 1.5 Mbit/s) and at 60 MHz (40, exact)" | info:116-117, 165; PROTOCOLS:87, 148 | 33, 1%; 40 | `fw/usb_ls_device.s:125` (`BITT`); R-W at 50 and 60 MHz | 50e6/33 = 1.515 Mbit/s (+1.0%); 60e6/40 = 1.5 exact; assembles at 48, 50, 60 MHz (253 words) | confirmed |
| I13 | 10BASE-T needs a multiple of 20 MHz: 60 MHz (3 cycles per half-bit), 40, 20; at 50 MHz `eth_10bt_tx.s` refuses to assemble | info:118-120, 166; PROTOCOLS:27 ("60 MHz only") | 3; 40, 20; refuses at 50 | R-W with `-D CLK_HZ=` 60/40/20/50e6 | 88 words at 60, 40, 20; at 50: "assertion failed: ... multiple of 20 MHz" | confirmed |
| I14 | host SPI "up to clk/8" | info:124 | clk/8 | `docs/SEMANTICS.md:367-368` (half-period >= 4 cycles); `scripts/check_all.sh` cocotb | stated in the spec; no test was found that runs SCK at exactly clk/8 | needs run (and a test at the limit would make it a reproducer) |
| I15 | a `PINS` read returns three pin bytes then a fourth byte of 0 | info:140-141 | 3 + 1 | `test_mut_host.test_reads_of_ctrl_pins_pinout_and_unmapped_registers` | passes in CI-TEST-s3b | confirmed |
| I16 | firmware pin numbers: `uio` 0-7, `ui` 8-15 (`ui[7:3]` = 11-15), `uo` 16-23 (`uo[7:2]` = 18-23) | info:147-149 | as stated | `src/tt_um_ahan17x_keyer.v:15-21` | same | confirmed |
| I17 | firmware table limits: `spi_slave.s` SCK up to clk/20; `i2c_slave.s` table up to 64 bytes; `jtag_master.s` scans of 1 to 256 bits, TCK up to clk/36; `swd.s` SWCLK up to clk/24; `ws2812.s` 800 kbit/s | info:159-164 | as stated | the headers of those files (`spi_slave.s:40`, `jtag_master.s:57-59`, ...) state them; `tools/test_fw_*.py` | stated in the sources; the tests passed in CI-CHECK-s3b, but no test was found that prints these limits | needs run (a test per limit would make each one confirmed) |
| I18 | `usb_ls_device.s`: responses start "3.7 to 4.7 bit times" after the host's packet (allowed 2 to 6.5) | info:165 | 3.7-4.7; 2-6.5 | `fw/usb_ls_device.s:86-89` (formula); `tools/test_fw_usb_ls_device.py:301` asserts 2-6.5 | header: 3.72-4.72 at T = 32 (48 MHz); the header's formula gives 3.68-4.68 at T = 40 (60 MHz, the row's clock); the test asserts only the 2-6.5 window | needs run (only the window is checked) |
| I19 | `usb_ls_device.s` "253 of 256 words" | info:165; SUBMISSION:81 ("253-word") | 253 | R-W | 253 (prints "of 512": tile 0 has 512) | confirmed (253); "of 256" holds on tiles 1-2 only |
| I20 | `eth_10bt_tx.s`: link pulses every 16 ms; EtherType 0x88B5; up to 15 payload bytes; frame up to 1474 bytes; 88 words | info:166; SUBMISSION:83-84 (88 words) | 16 ms; 0x88B5; 15; 1474; 88 | `fw/eth_10bt_tx.s:31,69,131,204`; R-W; `tools/test_fw_eth_10bt_tx.py` measures the 1474-byte frame and the pulse spacing | 64 ticks x 250 us = 16 ms; 0x88B5; 1 + 15 + 1440 = 1456 data bytes, 1474-byte frame; 88 words; tests passed in CI-CHECK-s3b | confirmed |
| I21 | "hardened at 60 MHz, and 60 MHz is the default everywhere" | info:199-203 | 60 MHz | `src/config.json` `CLOCK_PERIOD` 16.667; `info.yaml` `clock_hz: 60000000`; CI-GDS-s3b "No setup violations found" | 60 MHz | confirmed for the chip and the firmware sources; **not** for the cocotb suite: `test/test.py:40` assembles at 50 MHz and `test/sigrok_dump.py:151` records at 50 MHz (see D2) |
| I22 | demo board: clock from 120 MHz with integer dividers, 60 MHz exact; "+92 ppm" measured on one board; the FAQ's "+-100 ppm"; GPIO map (SCK GP17, MOSI GP18, CS_n GP19, MISO GP33) | info:197-212 | as stated | external: `docs/FACTS.md` C15 (clock, +92 ppm), T8 (GPIO map), E1 (100 ppm) | the rows say the same | no reproducer (external facts; FACTS rows hold the sources) |
| I23 | selftest "writes and reads back all 256 program words"; expected output "selftest passed, ISA version 3" | info:223-226 | 256 words; ISA 3 | `src/keyer_isa.vh:4`; `tools/keyer_isa.py:25`; `tools/keyerhost.py:1295` | ISA version **4** (`KEYER_ISA_VERSION 8'd4`); tile 0 (selected after reset) has 512 words, which the driver reads back on ISA 4 | stale |
| I24 | UART divider for 115200 baud: 521 at 60 MHz, 434 at 50 | info:231-232, 264 | 521; 434 | `keyerasm.py fw/uart.s -l /dev/stdout [-D CLK_HZ=50000000]` (`ldw r1, BAUD_DIV`) | 0x0209 = 521; 0x01B2 = 434 | confirmed |
| I25 | "the 37-word firmware" (`uart.s`) | info:263; VERIFICATION:63 | 37 | R-W | 37 | confirmed |
| I26 | step 4 records "into the 117 words above the 139-word firmware (base 8B, length 75)" | info:289-290; VERIFICATION:65 (139) | 117; 139; 0x8B; 0x75 | R-W on `fw/i2c_master.s -D I2C_Q=30` | 139 words; 0x8B = 139, 0x75 = 117, 139 + 117 = 256: right for a 256-word tile, but the host reaches tile 0 (512 words) after reset, where 373 words are free (I10) | confirmed arithmetic; see D1 |
| I27 | the capture listing: 102 entries, 4988 cycles = 83.133 us at 60 MHz; first deltas 36, 86, 36; RESTART at @2478 (41.300 us); STOP at @4988; "2 transfers, 0 errors" | info:314-326 | as stated | `cd test && make COCOTB_TEST_FILTER=test_host_capture_decode_i2c` (prints nothing by default; the listing has to be printed from the test) | not run (4988/60 = 83.133 and 2478/60 = 41.300 are consistent) | needs run |
| I28 | `I2C_Q=30`: about 400 kHz at 50 MHz, 480 kHz at 60; `I2C_Q=36`: about 400 kHz at 60; default (200 at 60 MHz): "about 80 kHz" | info:329-332 | 400; 480; 400; 80 kHz | `tools/test_fw.py::test_i2c_master_standard_mode_at_clk_hz` asserts 90 < f <= 100 kHz for the default (I2C_Q 200 at 60 MHz); `fw/i2c_master.s:21-24` ("about 96 and 97 kHz") | default: 90-100 kHz (test passed in CI-CHECK-s3b), not 80; the Q=30/36 figures: nothing measures them | stale (80 kHz); no reproducer (400/480/400) |

## 3. docs/VERIFICATION.md (s3b 00a4941)

| # | Claim (short quote) | Where (all places) | Value stated | Reproducer | Value today | Status |
|---|---|---|---|---|---|---|
| V1 | "State: 2026-10-06, after session 7" | V:5-6 | 2026-10-06 | the file itself | sections are dated up to 2026-12-11 (V:546, 681) | stale (header) |
| V2 | `check_all.sh` runs layers 1-6 and 9 in "about twelve minutes" | V:14-15 | ~12 min | `check` workflow (runs `bash scripts/check_all.sh`) | 3 h 52 min (CI-CHECK-s3b), 4 h 01 min (master 50564377851); the pytest step alone 41 min | stale |
| V3 | layer 2: "504 pytest cases (131 model ..., 9 mutation tool, 37 timing check, 327 layer 3)" | V:23; SUBMISSION:103 | 504 (131/9/37/327) | R-PY `tools/`; `tools/test_mutate.py`; `tools/test_keytiming.py` | 2,972 collected on s3b (2,938 on fw; 104 judge files included); test_mutate 10; test_keytiming 394; layer-3 set 385 | stale |
| V4 | layer 3: "12 programs, 11 models, 317 pytest cases; 10 cases of published and hand-built vectors" | V:24, 87; SUBMISSION:105-108 | 12; 11; 317; 10 | R-PY `tools/test_fw.py tools/test_fw_*.py tools/test_protomodels.py` | 385 collected in 13 files (adds `can`, `eth_10bt_echo`, `xbar_v2`), of which `test_protomodels.py` 10 | stale (317, 12 programs); confirmed (10 vectors) |
| V5 | layer 3 table, words: uart 37, spi_master 31, i2c_master 139, capture_demo 17, spi_slave 55, i2c_slave 86 + 2 per data byte, jtag_master 67, swd 117, ps2_host 79, ws2812 33 | V:63-72 | as stated | R-W | 37, 31, 139, 17, 55, 86, 67, 117, 79, 33 | confirmed |
| V6 | layer 3 table, cases: uart 4, spi_master 1, i2c_master 4, spi_slave 18, i2c_slave 35, jtag_master 88, swd 27, ps2_host 34, ws2812 18 | V:63-72 | as stated | R-PY per file (`test_fw.py` split by test function) | uart 6, spi_master 6, i2c_master 6, spi_slave 20, i2c_slave 36, jtag_master 89, swd 29, ps2_host 36, ws2812 19 | stale |
| V7 | the I2C slave's table "up to 64 bytes takes 128 words" | V:74-75; info:160 | 64 B; 128 words | `fw/i2c_slave.s` header | not checked | needs run (`tools/test_fw_i2c_slave.py`) |
| V8 | layer 4: "78 cocotb tests in 14 modules" | V:25; SUBMISSION:109 | 78; 14 | `COCOTB_TEST_MODULES` in `test/Makefile:110`; `grep -c '^async def test_'`; CI-TEST-s3b | 102 tests in 19 modules; CI-TEST-s3b: TESTS=102 PASS=99 SKIP=3 | stale |
| V9 | layer 1: compile "of the eight source files" | V:36 | 8 | `info.yaml` `source_files`; `ls src/*.v` | 21 | stale |
| V10 | layer 5: proofs pass (FIFO, pins, core, capture, serializer; crossbar, lineage) | V:26, 140-146, 186-233; info:180-182; SUBMISSION:120-128 | all pass | the formal steps of `check_all.sh` | all PASS in CI-CHECK-s3b (pins, fifo prove + bmc, core PDR, xbar n2/n3/n8, lineage_s1 bmc + prove, legacy_s0 equiv 5724/5724, enoff n2/n3/n8, lineage n2/n3/n8, capture prove + cover, 12 ser tasks) | confirmed |
| V11 | proof sizes and times: FIFO BMC depth 20, "about 45 s"; pins 1 s; core 5 to 9 s; capture 1 s; ser "about 2 min", BMC depth 88 to 200 | V:142-146 | as stated | `cd formal && yowasp-sby -f ...` | CI runner: core PDR 6.13 s; fifo_bmc done 71 s after fifo_prove; other times not separable from the log | needs run (times are machine-dependent; CI gives only some) |
| V12 | "seven seeded faults each fail a task" (ser) | V:152 | 7 | none found | not found | no reproducer (a script that seeds them would be) |
| V13 | "a proof was the first failing check for 1 of 128 killed mutants; five capture mutants" | V:156-158 | 1 of 128; 5 | `docs/mutation_sample.jsonl` (first pass not kept) | not recomputable | no reproducer (historical) |
| V14 | equivalence: "776 of 776 points" (D-028), "533 of 533 points against master, 7 s" | V:165-168 | 776; 533, 7 s | `bash formal/equiv_core.sh REF` | the D-028 script was not kept; today on master: 587 of 587 in 24 s (master check 50564377851, a different reference) | no reproducer (776); needs run (533: needs the old `waitd-csa` pair) |
| V15 | lineage s1: "228 flops", "9 stated exceptions", k = 1, BMC depth 24, "about 4 min" | V:189-193 | 228; 9; 1; 24; ~4 min | `bash formal/lineage_s1.sh all` | CI-CHECK-s3b: "228 flops matched (11 widened, 9 with a stated exception), 5 0.7-only"; depth 24, k 1; 355 s + 105 s = 7.7 min | confirmed (228, 9, 24, 1); stale (time on CI: 7.7 min) |
| V16 | lineage stage 2: N = 2, 3, 8; "38 s, 46 s and 98 s"; N = 1 not proved ("z3 did not finish in 5 minutes") | V:215-222, 231-233 | as stated | `cd formal && ./run_pdr.sh lineage.sby n2 n3 n8` | PASS for n2, n3, n8 in CI-CHECK-s3b; times not in the log | confirmed (pass); needs run (times); no reproducer (N = 1 attempt) |
| V17 | layer 7: "the 25 tests that do not read RTL internals (23 in the runs logged so far)" | V:28 | 25 (23) | CI-GDS-s3b job `gl_test` | TESTS=102 PASS=35 FAIL=0 SKIP=67 | stale (35) |
| V18 | pdn_check, run 49663652464 (N = 2): "18 shorts, nine per macro"; worst IR drop 0.230 mV (VPWR), 0.236 mV (VGND) | V:282-284 | 18; 0.230; 0.236 mV | CI-PDN job `pdn_check (50219179772)` | s3b layout (3 macros): 27 shorts on 18 OBS rectangles, 0 problems; worst IR drop 0.338 mV (VPWR), 0.332 mV (VGND); the cut rail refused | stale (for the submitted layout) |
| V19 | Tiny Tapeout's SRAM example: PSM-0069 with "nine PSM-0043 shorts" | V:261-266 | 9 | CI-PDN job `example` | "1 SRAM instances; 9 shorts ... 0 problems" | confirmed |
| V20 | the macro GDS has no Metal4 in "its 57 Metal4 OBS rectangles"; `tools/test_pdn_check.py` "(16)" | V:265-266, 284 | 57; 16 tests | `.venv/bin/python3 -m pytest -q tools/test_pdn_check.py` (needs `gdstk`) | 18 passed, the 57 asserted (lines 188, 205) | confirmed (57); stale (16 -> 18) |
| V21 | old flow IR drop "0.23 mV" (run 48820628745) | V:287-289 | 0.23 mV | that run's artifacts | not re-read (historical, pre-D-061 flow) | no reproducer today (historical) |
| V22 | "LVS 0 on every merged run" | V:285 | 0 | CI-GDS-s3b log | "Check for LVS errors clear." | confirmed (s3b run) |
| V23 | mutation, full campaign: 2,118 mutants; 2,021 killed; 97 equivalent (47 Yosys: 27 module level, 20 top level; 26 miter; 24 written reason); 0 survivors, 0 errors | V:29, 485, 496-497, 559-560, 571-575; SUBMISSION:132-138, 171-172 | as stated | `docs/mutation_full.jsonl` (status and note fields); `python3 tools/mutate.py list` | the jsonl says exactly that (2,021 killed; 73 equivalent = 27 module + 20 top + 26 miter; 24 `survived` rows, every one in `tools/mutate_equivalents.md`). **But it is the campaign on master 7c6629b (before the 8x4 merge)**: `mutate.py list` on s3b's RTL gives 2,259 mutants in the default files (ser 625, capture 437, core 468, host 369, top 9, ...) plus 367 in `keyer_tile.v`/`keyer_front.v`/`keyer_xbar.v` | stale (for the submitted RTL); mutation run 50898517842 on s3b is in progress |
| V24 | per-file table of the second campaign (capture 357, core 466, fifo 35, host 357, imem 15, isa 107, pins 194, ser 499, top 88) and "577 new ones (499 ser, 40 core, 18 pins, 10 header, 10 top)"; "2 h 11 min" | V:466-485 | as stated | `docs/mutation_full.jsonl` grouped by `file` | the jsonl matches every per-file count | confirmed (as a record of that campaign) |
| V25 | sample of 2026-10-04: "150 of the 1,535 mutants", 141 killed, 9 equivalent; the two tables | V:301-321, 350 | 150; 1,535; 141; 9 | `docs/mutation_sample.jsonl` | 150 rows: 141 killed, 4 equivalent, 5 documented (9) | confirmed (150, 141, 9); no reproducer (1,535) |
| V26 | first pass: 26 cocotb tests, 128 killed, 22 left (15 survivors, 2 proved, 5 inconclusive); 13 gaps; 9 new tests; "about 51 s per mutant", "16 shards", "roughly 45 minutes a shard" | V:323-357 | as stated | none (first-pass rows were replaced) | | no reproducer (historical) |
| V27 | first full campaign (run 37260274984): 1,542 mutants, 1,365 killed, 135 not killed, 42 equivalent; verdicts 80 / 46 / 9; "1,445 killed, 88 equivalent ... 99.4%"; then "1,450 killed, 92 equivalent" | V:359-404 | as stated | the run's artifacts; the jsonl was replaced by the second campaign | not recomputable from the repo | no reproducer (historical) |
| V28 | "The 19 new tests (`test_mut_host.py`, 9 ...; `test_mut_core.py`, 10)" | V:406-407 | 19 (9 + 10) | `grep -c '^async def test_' test/test_mut_host.py test/test_mut_core.py` | 20 (10 + 10) | stale |
| V29 | killing-check table (34, 30, 17, ...) | V:438-464 | as stated | first campaign only | | no reproducer (historical) |
| V30 | miter: 26 proved, 17 no verdict, 7 outside; 1,200 s and 3,600 s per mutant; "10 to 25 s" | V:520, 530-534 | as stated | `python3 tools/mutate.py prove-equivalents docs/mutation_full.jsonl --engine pdr,scorr2 --timeout 300` | the jsonl carries 26 miter proofs; 17/7 not recomputed | confirmed (26); needs run (17, 7, times) |
| V31 | freeze campaign (run 48822072125): 13 of 16 shards (1,721 mutants) on attempt 1; 2 errors re-proved in 597 and 607 s; 26 / 16 / 7 / 1 on the 50 rows; "first difference on MISO in frame 229"; "37 notes updated" | V:553-575 | as stated | the run; `tools/miter_cex.py` | not re-run | no reproducer today (historical; the counterexample replay could be re-run with `tools/miter_cex.py`) |
| V32 | the 50 rows of `tools/mutate_equivalents.md` | V:503, 563 | 50 | count rows with a mutant id | 53 | stale |
| V33 | layer 9: "38 `WAITD` sites in 12 programs", none late or unbounded, three waivers | V:30, 611-617 | 38; 12; 3 | R-TIM on the 12 programs of README:41 | 4+3+13+0+0+0+4+3+2+4+3+2 = 38, 0 faults, 3 waived | confirmed |
| V34 | tightest paths: `spi_master.s` 6 slots of 7; `ws2812.s` 8 of 11; `usb_ls_device.s` 15 of 48 | V:618-621 | 6/7; 8/11; 15/48 | R-TIM (`-v`) | at the 60 MHz default: 6/7; **8 of 14**; **15 of 80 (60 if the tick phase is against it)**. 8 of 11 holds at 50 MHz, 15 of 48 at 48 MHz | stale (figures are for the old default clocks) |
| V35 | `tools/test_keytiming.py`: "37 pytest cases" | V:23, 585 | 37 | R-PY | 394 | stale |
| V36 | layer 10: "10 recordings, 12 cases, 22 checks" | V:31, 644, 681-682, 695 | 10; 12; 22 | `test/sigrok_cases.json`; CI-SIGROK-s3b | 14 cases (adds `i2c_pair`, `can_pair`), 12 recordings + 1 synthetic line, 24 checks, all "agree" | stale |
| V37 | `host_spi`: 542 MOSI bytes, 542 MISO bytes; `usb_ls`: 37 packets, two bus resets; `ws2812`: seven LEDs and the reset; MIDI at 31,250 baud | V:669, 677-679 | 542; 37; 2; 7 + reset; 31,250 | CI-SIGROK-s3b | 542 / 542; 37; 2; 8 items (7 LEDs + reset); midi 2 messages at 31,250 | confirmed |
| V38 | `uart_tx` decoded at "1.25 MBd from the divider" | V:668 | 1.25 MBd | `test/sigrok_cases.json:24` (`round(clock_hz / baud_div)`) and the test's divider | consistent with 50 MHz / 40; not printed | needs run (the JSON written by the test holds it) |
| V39 | decoders pinned at libsigrokdecode `71f4514430`; sigrok-cli 0.7.2, libsigrokdecode 0.5.3 | V:661-664, 681 | as stated | `scripts/sigrok_decoders.sh:17`; `sigrok-cli --version` | `REV=71f451443029...`; sigrok-cli 0.7.2 on this Mac | confirmed |
| V40 | recordings at "50 MHz, 48 MHz for USB" | V:647-648 | 50; 48 | `test/sigrok_dump.py:151` (`clock_hz=50e6`); `test/test.py:40` | 50 MHz default | confirmed (and see D2) |
| V41 | sigrok's UART decoder read a line "2.4% off (divider 41 for 40)" | V:697 | 2.4% | none | 41/40 = 2.5% (the doc's 2.4% is 1 - 40/41) | no reproducer (one-off experiment) |

## 4. docs/SUBMISSION.md (s3b 00a4941)

Rows already in sections 1-3 are listed there with their SUBMISSION lines.

| # | Claim (short quote) | Where (all places) | Value stated | Reproducer | Value today | Status |
|---|---|---|---|---|---|---|
| S1 | numbers "are those of docs/AREA.md (run 43237692551 ...) and docs/VERIFICATION.md as of 2026-11-12" | S:4-6 | run 43237692551 | the file | S:43 cites run 48881681070 and S:148 run 43237692551 again; AREA's latest for s3b is 50219179772 | stale (and see D5) |
| S2 | program memory "256 words of 16 bits in an SRAM macro" | S:37-38 | 256; one macro | as I4 | tile 0 512 words, tiles 1-2 256; three SRAM macros | stale |
| S3 | "15,403 standard cells plus the macro, 21.3% of an 8x4 ... block" | S:39-40 | 15,403; 21.3% | CI-GDS-s3b: `python3 scripts/gds_report.py 50219179772` (downloads 300 MB; not run here) | 76.2% (CI log: last `DPL-0009 Utilization: 76.2%`); cells: AREA.md records 56,839 + three SRAMs from gds_report.py | stale (utilisation confirmed from the log; cell count needs `gds_report.py`) |
| S4 | "signed off at 50 MHz with setup met at all three corners (+13.55 ns fast, +10.01 ns typical, +3.98 ns slow)" on LibreLane 3.1.0rc1, run 48881681070 | S:41-43 | 50 MHz; +13.55 / +10.01 / +3.98 | `src/config.json` `CLOCK_PERIOD`; CI-GDS-s3b | 60 MHz (16.667 ns); "No setup violations found", "No hold violations found"; AREA.md records +9.182 / +7.210 / +2.767 ns (the log's STA table is truncated: the setup WS columns start 9, 7, 2) | stale |
| S5 | "Nine layers of checks" | S:98-99 | 9 | VERIFICATION's layer table | 10 layers (plus 6a and 6b) | stale (D3) |
| S6 | merge rule: clean run "under 40% utilisation" | S:145-148 | < 40% | AREA.md merge rule; CI-GDS-s3b | 76.2%; AREA says s3b "meets the layout part of the merge rule", so the rule itself has changed since this was written | stale |
| S7 | last run (43237692551) "one capacitance entry (a memory output pin 3.8% over its 64 fF limit) ... no slew or routing entry" | S:148-150 | 1 cap entry; 3.8%; 64 fF | CI-GDS-s3b log | "No max slew violations found", "No max cap violations found", routing DRC clear | stale (0 entries today) |
| S8 | `docs/BUGS.md` "61 rows: six in the RTL" | S:152-155 | 61; 6 | `grep -cE '^\| *[0-9]+ *\|' docs/BUGS.md`; rows whose "Where" starts `src/` and names a `.v` file | 130 rows (ids 1 to 131; no row 128); 9 RTL rows (9, 12, 13, 14, 15, 56, 104, 105, 107) by that rule | stale |
| S9 | decisions "D-001 to D-056" | S:180 | D-056 | `grep -oE '^#+ D-[0-9]+' docs/DECISIONS.md \| tail -1` | D-092 | stale |
| S10 | competition facts "rows C1 to C13 of docs/FACTS.md, checked against the post on 2026-12-11" | S:11-13 | C1-C13 | `docs/FACTS.md` | C1 to C25 exist; CLAUDE.md requires a fresh fetch of the post before relying on it | no reproducer (needs a fresh fetch, not a command) |
| S11 | the 253-word USB program, the 88-word 10BASE-T program | S:81, 83-84 | 253; 88 | R-W | 253; 88 | confirmed |
| S12 | mutation "73 proved with Yosys and abc, 47 of them from any state and 26 by a sequential miter ... 24 argued in writing"; "2,021 of 2,021 non-equivalent faults" | S:132-138, 171-172 | as stated | as V23 | the jsonl matches; RTL has changed since | stale (for the submitted RTL; see V23) |

## 5. docs/PROTOCOLS.md (fw bd02148)

### 5.1 Grouped claims

| # | Claim (short quote) | Where (all places) | Value stated | Reproducer | Value today | Status |
|---|---|---|---|---|---|---|
| PG1 | "Words are of 256"; usb_hid_keyboard "495 / 495 of 512" on "keyer-s1's 512-word tile 0" | PROTOCOLS:8, 83, 87 | 256; 512 for HID | `src/config.json` `MEM512=1` on s3b | tile 0 512, tiles 1-2 256 | confirmed (consistent with the s3b config; see D1 for the other files) |
| PG2 | "Every protocol also assembles at 60 and 50 MHz" | PROTOCOLS:13 | all | R-TIM on all 124 `fw/*.s` at 60 and 50 MHz | 248 runs, 0 timing faults, 1 failure: `eth_10bt_tx.s` at 50 MHz (expected, "60 MHz only", PROTOCOLS:27) | confirmed |
| PG3 | draw order of tier 1 (drand quicknet round 34880212, "2026-12-16 18:00 UTC") | PROTOCOLS:31-35, Order and No. columns | 45 pool numbers in order | `docs/catalogue.md` sections 2-3: fetch the round from both relays, check `sha256(signature) == randomness`, sort by `sha256("keyer-catalogue\|R\|n")` | both relays agree; order equals the table's 45 No. values; genesis + (34880212 - 1) x 3 s = 2026-12-16 18:00:00 UTC | confirmed (BLS signature itself not verified) |
| PG4 | draw order of tier 2 (round 34894612) | PROTOCOLS:91-96 | 60 pool numbers in order | as PG3 with `keyer-tier2` and 1 to 60 (catalogue 6.3) | equals the table's 60 No. values | confirmed |
| PG5 | tallies: tier 1 45 pass; brief item 4 1 pass; tier 2 60 judged, 59 pass, 1 fail (hdcp); plus 12 protocols before the catalogue | PROTOCOLS:35-157 | 45; 1; 59 + 1 | `ls tools/judges/test_judge_*.py \| wc -l` | 106 judge files = 45 + 1 + 59 + the UART reference judge | confirmed (counts) |
| PG6 | every "pass" on the ISS (judge, 60 and 50 MHz) | PROTOCOLS:37-157 Status | pass | `protocols` workflow job `judges` (`python -m pytest tools/judges -q -rxs` with sigrok) | run 50897726505 on fw 17f018d: 1,344 passed, none skipped (31 min). Since 17f018d only hdcp (removed) and amulet_ascii (added) changed under `fw/` and `tools/judges/`, and no ISS, assembler or model file changed: confirmed for 104 of the 105 pass rows. `amulet_ascii` (T60) has no completed run yet (50904090317 in progress) | confirmed (104); needs run (amulet_ascii) |
| PG7 | "keyer-s2 RTL" / "keyer-s3 RTL" and each row's RTL clock | PROTOCOLS:37-157 Tag and Clock | pass on the RTL | `protocols` workflow job `rtl` (nightly on master, or workflow_dispatch) | master nightly 50782966348 (3a1452f = keyer-s3 RTL, today): 104 of 104 `rtl_case` runs TESTS=1 PASS=1 (78 min). Covers every row on master; **T58 eeprom93xx, T59 mlx90614, T60 amulet_ascii are only on fw** and have no RTL run; on s3b's RTL: run 50908695029 (QA, qa 3729bd7, `src/` tree 926914b9 = s3b 00a4941's, judges and `fw/` as at s3b), 2026-12-21: job `rtl` 104 of 104 `rtl_case` runs TESTS=1 PASS=1 FAIL=0 (88 min), job `judges` 1,321 passed (37 min) | confirmed (101 rows on keyer-s3, 104 cases on s3b's RTL); needs run (T58-T60 on the RTL: not in s3b's catalogue) |
| PG8 | "Rate" column (105 rows: bit rates, clocks, cycles a bit) | PROTOCOLS:37-157 | as stated per row | the judges assert their timing windows but print no rate | arithmetic spot checks agree: flexray 60e6/2.5e6 = 24, 50e6/2.5e6 = 20; spdif round(60e6/6.144e6) = 10 -> 46.9 kHz, 8 -> 48.8 kHz at 50; usb 40 / 33 cycles; usb_power_delivery 50e6/166 = 301.2 kbit/s; lfast 12 / 10; aud 60/5 = 12 MHz, 50/5 = 10 MHz; maple_bus 46 / 60e6 = 767 ns, 40 / 50e6 = 800 ns | no reproducer (a judge that printed its measured bit time would be one) |
| PG9 | "Runs" and "Hand-ins" columns | PROTOCOLS:35-157 | per row | `docs/FACTORY_LOG.md` (a record) | not recomputable | no reproducer (process record) |
| PG10 | hdcp "had passed 17 of 17 on hand-in 1" | PROTOCOLS:124 | 17 | see P73 below | 17 | confirmed |

### 5.2 Per protocol: words at 60 / 50 MHz and judge test count

Reproducers R-W and R-T on fw bd02148. All 105 rows with a judge are
confirmed; `hdcp` is out of the entry and checked from s3b's copy.

| # | Claim | Where | Value stated (words; tests) | Reproducer | Value today | Status |
|---|---|---|---|---|---|---|
| P1 | 1 `ir_rc6`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:37 | 62 / 62; 14 | R-W, R-T | 62 / 62; 14 | confirmed |
| P2 | 2 `flexray`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:38 | 78 / 78; 12 | R-W, R-T | 78 / 78; 12 | confirmed |
| P3 | 3 `sle44xx`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:39 | 115 / 115; 10 | R-W, R-T | 115 / 115; 10 | confirmed |
| P4 | 4 `tdm_audio`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:40 | 32 / 32; 14 | R-W, R-T | 32 / 32; 14 | confirmed |
| P5 | 5 `wiegand`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:41 | 58 / 58; 9 | R-W, R-T | 58 / 58; 9 | confirmed |
| P6 | 6 `mdio`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:42 | 97 / 97; 14 | R-W, R-T | 97 / 97; 14 | confirmed |
| P7 | 7 `onewire_link`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:43 | 59 / 59; 9 | R-W, R-T | 59 / 59; 9 | confirmed |
| P8 | 8 `swim`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:44 | 164 / 164; 12 | R-W, R-T | 164 / 164; 12 | confirmed |
| P9 | 9 `tlc5620`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:45 | 63 / 63; 9 | R-W, R-T | 63 / 63; 9 | confirmed |
| P10 | 10 `t55xx`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:46 | 51 / 51; 13 | R-W, R-T | 51 / 51; 13 | confirmed |
| P11 | 11 `ir_nec`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:47 | 62 / 62; 35 | R-W, R-T | 62 / 62; 35 | confirmed |
| P12 | 12 `pjdl`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:48 | 82 / 82; 11 | R-W, R-T | 82 / 82; 11 | confirmed |
| P13 | 13 `dcf77`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:49 | 132 / 132; 12 | R-W, R-T | 132 / 132; 12 | confirmed |
| P14 | 14 `caliper`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:50 | 26 / 26; 10 | R-W, R-T | 26 / 26; 10 | confirmed |
| P15 | 15 `em4100`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:51 | 68 / 68; 9 | R-W, R-T | 68 / 68; 9 | confirmed |
| P16 | 16 `spdif`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:52 | 89 / 89; 10 | R-W, R-T | 89 / 89; 10 | confirmed |
| P17 | 17 `usb_power_delivery`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:53 | 254 / 254; 22 | R-W, R-T | 254 / 254; 22 | confirmed |
| P18 | 18 `dali`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:54 | 56 / 56; 9 | R-W, R-T | 56 / 56; 9 | confirmed |
| P19 | 19 `ir_rc5`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:55 | 32 / 32; 10 | R-W, R-T | 32 / 32; 10 | confirmed |
| P20 | 20 `st7735`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:56 | 36 / 36; 14 | R-W, R-T | 36 / 36; 14 | confirmed |
| P21 | 21 `seven_segment`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:57 | 208 / 208; 12 | R-W, R-T | 208 / 208; 12 | confirmed |
| P22 | 22 `aud`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:58 | 219 / 219; 21 | R-W, R-T | 219 / 219; 21 | confirmed |
| P23 | 23 `cjtag`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:59 | 131 / 131; 11 | R-W, R-T | 131 / 131; 11 | confirmed |
| P24 | 24 `i2s`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:60 | 71 / 71; 14 | R-W, R-T | 71 / 71; 14 | confirmed |
| P25 | 25 `ir_sirc`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:61 | 73 / 73; 16 | R-W, R-T | 73 / 73; 16 | confirmed |
| P26 | 26 `dsi`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:62 | 27 / 27; 11 | R-W, R-T | 27 / 27; 11 | confirmed |
| P27 | 27 `miller`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:63 | 68 / 68; 14 | R-W, R-T | 68 / 68; 14 | confirmed |
| P28 | 28 `sda2506`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:64 | 72 / 72; 10 | R-W, R-T | 72 / 72; 10 | confirmed |
| P29 | 29 `sdcard_sd`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:65 | 104 / 104; 13 | R-W, R-T | 104 / 104; 13 | confirmed |
| P30 | 30 `cec`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:66 | 62 / 62; 14 | R-W, R-T | 62 / 62; 14 | confirmed |
| P31 | 31 `maple_bus`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:67 | 131 / 131; 13 | R-W, R-T | 131 / 131; 13 | confirmed |
| P32 | 32 `avr_pdi`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:68 | 85 / 85; 14 | R-W, R-T | 85 / 85; 14 | confirmed |
| P33 | 33 `rc_encode`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:69 | 86 / 86; 12 | R-W, R-T | 86 / 86; 12 | confirmed |
| P34 | 34 `graycode`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:70 | 36 / 36; 10 | R-W, R-T | 36 / 36; 10 | confirmed |
| P35 | 35 `qi`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:71 | 76 / 76; 14 | R-W, R-T | 76 / 76; 14 | confirmed |
| P36 | 36 `ook`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:72 | 65 / 65; 9 | R-W, R-T | 65 / 65; 9 | confirmed |
| P37 | 37 `xy2-100`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:73 | 100 / 100; 11 | R-W, R-T | 100 / 100; 11 | confirmed |
| P38 | 38 `morse`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:74 | 126 / 126; 25 | R-W, R-T | 126 / 126; 25 | confirmed |
| P39 | 39 `stepper_motor`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:75 | 65 / 65; 13 | R-W, R-T | 65 / 65; 13 | confirmed |
| P40 | 40 `em4305`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:76 | 113 / 113; 12 | R-W, R-T | 113 / 113; 12 | confirmed |
| P41 | 41 `lfast`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:77 | 89 / 89; 12 | R-W, R-T | 89 / 89; 12 | confirmed |
| P42 | 42 `sae_j1850_vpw`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:78 | 52 / 52; 14 | R-W, R-T | 52 / 52; 14 | confirmed |
| P43 | 43 `sdq`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:79 | 81 / 81; 18 | R-W, R-T | 81 / 81; 18 | confirmed |
| P44 | 44 `microwire`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:80 | 199 / 199; 12 | R-W, R-T | 199 / 199; 12 | confirmed |
| P45 | 45 `am230x`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:81 | 70 / 70; 17 | R-W, R-T | 70 / 70; 17 | confirmed |
| P46 | HID `usb_hid_keyboard`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:87 | 495 / 495; 13 | R-W, R-T | 495 / 495; 13 | confirmed |
| P47 | T1 `nes_gamepad`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:98 | 24 / 24; 10 | R-W, R-T | 24 / 24; 10 | confirmed |
| P48 | T2 `ade77xx`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:99 | 76 / 76; 10 | R-W, R-T | 76 / 76; 10 | confirmed |
| P49 | T3 `ds28ea00`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:100 | 174 / 174; 11 | R-W, R-T | 174 / 174; 11 | confirmed |
| P50 | T4 `nrf24l01`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:101 | 85 / 85; 10 | R-W, R-T | 85 / 85; 10 | confirmed |
| P51 | T5 `mrf24j40`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:102 | 60 / 60; 14 | R-W, R-T | 60 / 60; 14 | confirmed |
| P52 | T6 `sipi`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:103 | 198 / 198; 10 | R-W, R-T | 198 / 198; 10 | confirmed |
| P53 | T7 `sdcard_spi`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:104 | 88 / 88; 14 | R-W, R-T | 88 / 88; 14 | confirmed |
| P54 | T8 `midi`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:105 | 29 / 29; 13 | R-W, R-T | 29 / 29; 13 | confirmed |
| P55 | T9 `ook_oregon`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:106 | 123 / 123; 10 | R-W, R-T | 123 / 123; 10 | confirmed |
| P56 | T10 `dmx512`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:107 | 50 / 50; 14 | R-W, R-T | 50 / 50; 14 | confirmed |
| P57 | T11 `max72xx`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:108 | 23 / 23; 10 | R-W, R-T | 23 / 23; 10 | confirmed |
| P58 | T12 `rfm12`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:109 | 79 / 79; 12 | R-W, R-T | 79 / 79; 12 | confirmed |
| P59 | T13 `onewire_network`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:110 | 187 / 187; 19 | R-W, R-T | 187 / 187; 19 | confirmed |
| P60 | T14 `ds243x`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:111 | 130 / 130; 16 | R-W, R-T | 130 / 130; 16 | confirmed |
| P61 | T15 `nunchuk`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:112 | 52 / 52; 12 | R-W, R-T | 52 / 52; 12 | confirmed |
| P62 | T16 `adf435x`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:113 | 30 / 30; 10 | R-W, R-T | 30 / 30; 10 | confirmed |
| P63 | T17 `st25r39xx_spi`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:114 | 54 / 54; 12 | R-W, R-T | 54 / 54; 12 | confirmed |
| P64 | T18 `x2444m`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:115 | 75 / 75; 13 | R-W, R-T | 75 / 75; 13 | confirmed |
| P65 | T19 `cc1101`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:116 | 36 / 36; 9 | R-W, R-T | 36 / 36; 9 | confirmed |
| P66 | T20 `pca9571`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:117 | 56 / 56; 13 | R-W, R-T | 56 / 56; 13 | confirmed |
| P67 | T21 `lm75`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:118 | 37 / 37; 23 | R-W, R-T | 37 / 37; 23 | confirmed |
| P68 | T22 `ad5626`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:119 | 36 / 36; 14 | R-W, R-T | 36 / 36; 14 | confirmed |
| P69 | T23 `sbus_futaba`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:120 | 61 / 61; 10 | R-W, R-T | 61 / 61; 10 | confirmed |
| P70 | T24 `adns5020`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:121 | 58 / 58; 10 | R-W, R-T | 58 / 58; 10 | confirmed |
| P71 | T25 `modbus`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:122 | 130 / 130; 15 | R-W, R-T | 130 / 130; 15 | confirmed |
| P72 | T26 `jtag_ejtag`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:123 | 75 / 75; 11 | R-W, R-T | 75 / 75; 11 | confirmed |
| P73 | T27 `hdcp`: words; "passed 17 of 17" | PROTOCOLS.md:124 | 68 / 68; 17 | fw/hdcp.s and its judge were removed on fw (8e5b378): R-W on s3b's copy; CI 50897726505 (fw 17f018d, which still had the judge) | 68 / 68; 17 = 1,344 passed in 50897726505 minus 1,327 (today's 1,337 judge items less amulet_ascii's 10; no other judge changed) | confirmed |
| P74 | T28 `lin`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:125 | 82 / 82; 13 | R-W, R-T | 82 / 82; 13 | confirmed |
| P75 | T29 `avr_isp`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:126 | 49 / 49; 11 | R-W, R-T | 49 / 49; 11 | confirmed |
| P76 | T30 `arm_tpiu`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:127 | 151 / 151; 11 | R-W, R-T | 151 / 151; 11 | confirmed |
| P77 | T31 `atsha204a`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:128 | 165 / 165; 13 | R-W, R-T | 165 / 165; 13 | confirmed |
| P78 | T32 `mxc6225xu`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:129 | 82 / 82; 10 | R-W, R-T | 82 / 82; 10 | confirmed |
| P79 | T33 `enc28j60`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:130 | 112 / 112; 10 | R-W, R-T | 112 / 112; 10 | confirmed |
| P80 | T34 `rtc8564`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:131 | 62 / 62; 14 | R-W, R-T | 62 / 62; 14 | confirmed |
| P81 | T35 `xfp`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:132 | 90 / 90; 13 | R-W, R-T | 90 / 90; 13 | confirmed |
| P82 | T36 `tca6408a`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:133 | 83 / 83; 10 | R-W, R-T | 83 / 83; 10 | confirmed |
| P83 | T37 `usb_packet`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:134 | 124 / 124; 13 | R-W, R-T | 124 / 124; 13 | confirmed |
| P84 | T38 `cfp`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:135 | 61 / 61; 11 | R-W, R-T | 61 / 61; 11 | confirmed |
| P85 | T39 `pjon`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:136 | 179 / 179; 11 | R-W, R-T | 179 / 179; 11 | confirmed |
| P86 | T40 `ad79x0`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:137 | 15 / 15; 13 | R-W, R-T | 15 / 15; 13 | confirmed |
| P87 | T41 `mcp230xx`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:138 | 101 / 101; 16 | R-W, R-T | 101 / 101; 16 | confirmed |
| P88 | T42 `edid`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:139 | 171 / 171; 14 | R-W, R-T | 171 / 171; 14 | confirmed |
| P89 | T43 `nrf905`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:140 | 54 / 54; 16 | R-W, R-T | 54 / 54; 16 | confirmed |
| P90 | T44 `ssi32`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:141 | 46 / 46; 15 | R-W, R-T | 46 / 46; 15 | confirmed |
| P91 | T45 `arm_itm`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:142 | 39 / 39; 10 | R-W, R-T | 39 / 39; 10 | confirmed |
| P92 | T46 `eeprom24xx`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:143 | 107 / 107; 9 | R-W, R-T | 107 / 107; 9 | confirmed |
| P93 | T47 `rgb_led_spi`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:144 | 30 / 30; 14 | R-W, R-T | 30 / 30; 14 | confirmed |
| P94 | T48 `jtag_stm32`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:145 | 125 / 125; 11 | R-W, R-T | 125 / 125; 11 | confirmed |
| P95 | T49 `ltc26x7`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:146 | 48 / 48; 10 | R-W, R-T | 48 / 48; 10 | confirmed |
| P96 | T50 `spiflash`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:147 | 89 / 89; 9 | R-W, R-T | 89 / 89; 9 | confirmed |
| P97 | T51 `usb_request`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:148 | 157 / 157; 15 | R-W, R-T | 157 / 157; 15 | confirmed |
| P98 | T52 `adxl345`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:149 | 42 / 42; 12 | R-W, R-T | 42 / 42; 12 | confirmed |
| P99 | T53 `ltc242x`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:150 | 40 / 40; 14 | R-W, R-T | 40 / 40; 14 | confirmed |
| P100 | T54 `ds2408`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:151 | 125 / 125; 9 | R-W, R-T | 125 / 125; 9 | confirmed |
| P101 | T55 `pan1321`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:152 | 74 / 74; 9 | R-W, R-T | 74 / 74; 9 | confirmed |
| P102 | T56 `ds1307`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:153 | 52 / 52; 10 | R-W, R-T | 52 / 52; 10 | confirmed |
| P103 | T57 `arm_etmv3`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:154 | 196 / 196; 11 | R-W, R-T | 196 / 196; 11 | confirmed |
| P104 | T58 `eeprom93xx`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:155 | 80 / 80; 11 | R-W, R-T | 80 / 80; 11 | confirmed |
| P105 | T59 `mlx90614`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:156 | 79 / 79; 12 | R-W, R-T | 79 / 79; 12 | confirmed |
| P106 | T60 `amulet_ascii`: words 60 / 50 MHz; judge tests | PROTOCOLS.md:157 | 75 / 75; 10 | R-W, R-T | 75 / 75; 10 | confirmed |

---


## Re-check after the hardware session's docs truth pass (Q-008 item 7)

Read 2026-12-22 from `origin/h3` at 384d9a0 (`docstruth` merged through
`integ`; `git show`, no checkout): `README.md`, `docs/info.md`,
`docs/VERIFICATION.md`, `docs/SUBMISSION.md`. The four files now say
which commit their counts are from: s3b 00a4941, the commit this file's
rows were confirmed on, and hardening run 50219179772.

**Every one of the 32 stale rows and the nine disagreements is fixed**
against the values this file gives for s3b 00a4941, with five kept on
purpose as dated history next to today's figure:

| Rows | Now in the text | Verdict |
|---|---|---|
| R5, R7, D4 | README: CAN in the list, the rest by `docs/PROTOCOLS.md`; `fw/` listed by role; every file takes `CLK_HZ`, 60 MHz unless set | fixed |
| I4, D1, S2 | info:23 512 / 256 words; SUBMISSION:41-44 the same, three SRAM macros | fixed |
| I23, D7 | info:296-301 selftest per tile: ISA version 4 on tile 0, 3 on tiles 1 and 2 (red team 2 reads the same IDs) | fixed |
| I28, D6 | info:438 "between 90 and 100 kHz at its default `I2C_Q`" (the test's bounds) | fixed |
| D8 | info:60 "adds six SPI registers", 0x70 to 0x75 listed | fixed |
| D2 | README, info and SUBMISSION: 60 MHz; VERIFICATION:721-722 keeps 50 MHz (48 for USB) as the clock the sigrok tests record at, which is what the tests do | fixed |
| V1, V2 | state 2026-12-22; `check` about four hours (3 h 52 min, 4 h 01 min; pytest 41 min) | fixed |
| V3, V35 | 2,972 cases in `tools/`; 394 in `test_keytiming.py` | fixed (s3b) |
| V4, V6 | 385 cases in 13 files; per-program table uart 6 ... jtag_master 89 | fixed (s3b) |
| V8 | 102 cocotb tests in 19 modules | fixed (s3b) |
| V9 | 21 source files | fixed (also on h3) |
| V15 | 355 s and 105 s (`check` 50249006939); A10 added for D-100 | fixed |
| V17 | 35 passed, 67 skipped, 0 failed (run 50219179772) | fixed |
| V18, V20 | today's pdn_check (27 shorts on 18 OBS rectangles, 0.338 / 0.332 mV); the 2-macro figures kept as history; `test_pdn_check.py` (18) | fixed |
| V23, V32, D9, S12 | mutation figures labelled as the campaign on master 7c6629b (2026-12-11, before 8x4); "50 documented rows (the file has 53 rows today)" | fixed (as history) |
| V28 | `test_mut_host.py` 10 tests today | fixed |
| V34 | 6 of 7; 8 of 14; 15 of 80 at 60 MHz, the 50 and 48 MHz figures as history | fixed |
| V36 | 12 recordings and one synthetic line, 14 cases, 24 checks | fixed |
| S1, D5 | run 50219179772 throughout; the freeze candidate's run to replace it | fixed |
| S3, S6, S7 | 56,839 cells + three macros, 76.2 %; merge rule a clean run at 60 MHz; no slew, cap or routing entry | fixed |
| S4 | 60 MHz, setup met at all three corners (+9.182 / +7.210 / +2.767 ns), hold met | fixed (slacks as AREA.md records them; not re-read from the run log here) |
| S5, D3 | "Ten layers of checks" | fixed |
| S8 | BUGS "153 rows, ids 1 to 154 with no 128: 10 in the RTL" | fixed when written; 156 rows on h3 |
| S9 | D-001 to D-100 | fixed |

The QA paragraph (SUBMISSION:195-204) checks against docs/QA.md: 13
findings against the chip and contract (H1, H2, H2a, H3, S1 to S9), H3
fixed in the RTL and twelve settled in the contract; T1 and T2 in the
timing checker, with no verdict changed on the shipped firmware (QA.md,
"Timing checker against the model").

**Moved already on the freeze candidate** (h3 384d9a0, counted today the
same way as the rows above): cocotb **106 tests in 20 modules** (V8 says
102 in 19); `pytest --collect-only tools/` **3,034** (V3 says 2,972);
`docs/BUGS.md` **156 rows** (S8 says 153); `tools/mutate_equivalents.md`
**55 rows** (V32 says 53); source files 21 (unchanged). The texts say
their counts are those of s3b 00a4941, so none of these is wrong as
written, but a write-up that states them for the submitted chip needs them
counted again on the freeze commit, with the hardening figures of h3's own
evidence run. That re-count is this file's next pass, on the frozen tree.

## Re-count on the frozen tree (rtl-freeze)

Counted 2026-12-23 on `rtl-freeze` = `keyer-s5` = ff7279b (D-101 3; `src/`
tree 11695fed), with `git show` and the logs of the runs named. ff7279b's
own tag runs were cancelled as duplicates (HANDOFF), so the CI figures
come from the runs on the same commit pushed as `h3`, and the hardening
figures from run 51012864700. That run was on h3 384d9a0, whose `src/`,
`info.yaml` and `macro/` equal ff7279b's (the 384d9a0..ff7279b diff is
`tools/keytiming.py`, `test/Makefile`, tests and docs).

**The README's `[re-count]` marks** (branch `readme` at fde73b6: eight marks; the ninth
occurrence of the string is the legend at README:13):

| README mark | Rows | Value on rtl-freeze | Reproducer | Status |
|---|---|---|---|---|
| "Utilisation. **[re-count]**% of the 8x4 block" | S3 | **75.9 %** (standard cells 73.7 %); 56,862 standard cells (4,952 sequential, 18,634 timing-repair buffers) and 3 SRAM macros | `python3 scripts/gds_report.py 51012864700 --dir SCRATCH` (downloads the run's artifacts); the gds job log's last `DPL-0009 Utilization: 75.9%` | confirmed |
| Results, Hardening: "... and the gate-level tests. **[re-count]**" | S3, S4, S7, V22, V17 | 60 MHz; setup **+9.517 / +7.617 / +2.079 ns** (fast / typical / slow), hold +0.053 / +0.223 / +0.498 ns, 0 violations at every corner; max slew 0, max cap 0, max fanout 0; routing DRC 0; LVS 0; antenna 0; precheck: all ten checks pass; gate level `TESTS=106 PASS=35 FAIL=0 SKIP=71` | gds_report.py as above; gds job log ("Check for LVS errors clear.", "No setup / hold / max slew / max cap violations found"); job `gl_test` 157607108023 | confirmed |
| Protocols: "**[re-count]** protocols pass hidden tests" | PG5 | **At ff7279b: 103** = 45 tier 1 + `usb_hid_keyboard` + 57 tier 2, 0 fails (FACTORY.md tally; 104 judge files = those + the UART reference judge). **On fw 62c083c (today): 105** = 45 + 1 + 59, and 1 fail (`hdcp`, see D10) | `git show REF:docs/FACTORY.md` (tally); `git ls-tree --name-only REF tools/judges/ \| grep -c 'test_judge_.*\.py$'` | confirmed for each ref; **which one ships is open (D10)** |
| "... and **[re-count]** of tier 2" | PG5 | **57** at ff7279b; **59 of 60** on fw 62c083c | as above | as above |
| Verification: "lockstep from reset on all three tiles (**[re-count]** tests)" | V8 | **111 cocotb tests in 21 modules** (default build: 107 passed, 4 skipped; at NCORES=3: 109 passed, 2 skipped; the hybrid NCORES=3 MEM512=1 build: 110 passed, 1 skipped; 0 failed in each) | `COCOTB_TEST_MODULES` in `test/Makefile:110`; `check` 51201942231 and `test` 51201942239 on ff7279b | confirmed |
| Verification: "Mutation testing ... (**[re-count]** on the frozen RTL)" | V23 | **Not yet counted:** the full campaign on rtl-freeze (3,111 mutants in runs 51237659057, 51237673114, 51237686716, 51237699989) is running | `tools/mutate.py report --expected` on the four runs | needs run (the hardware session's campaign) |
| "A separate QA session fuzzed the RTL against the model for **[re-count]** cycles" | Q1 (new) | As of 2026-12-26 **34.54 billion** (34,157.5 M RTL, 385.6 M gate level), 0 divergences; master's README, EVIDENCE and VERIFICATION still give 9.17 billion (2026-12-23), true and out of date. At this row's first count: 7.75 billion compared cycles (7,667.9 M at RTL; 86.8 M on the gate-level netlist of run 51012864700), 0 divergences. Over every candidate since 2026-12-21: 13.07 billion. Both still grow while the farm runs; the write-up should state a date | `python3 tools/qa/fuzz_tally.py` (its "final candidate" line and total; `test/qa/fuzz/ledger.json`) | confirmed (as of 2026-12-23 04:30 UTC) |
| Limitations: "**[re-count]** of the cocotb tests" at gate level | V17 | **35 of 106** passed at gate level (the 71 others read RTL internals and skip), in run 51012864700. The frozen tree has 111 tests: the 5 added since 384d9a0 are not in that run | job `gl_test` 157607108023 | confirmed for the run; say "35 of the 106 tests the evidence run had" or re-run gl_test on ff7279b. D-104 2 ("Today 35 of 102 cocotb tests run on the netlist") takes 102 from s3b's count: the evidence run had 106, the frozen tree has 111 |

**The other counts that moved since s3b**, on ff7279b: `pytest tools/` in
`check` 51201942231: **2,095 passed, 939 skipped, 13 xfailed** (3,047; V3
says 2,972 on s3b); `docs/BUGS.md` **163 rows, ids to 167** (S8 says 153);
`tools/mutate_equivalents.md` **55 rows** (V32 says 53); source files
**21** (unchanged). The protocols `judges` job of run 51201942342 on
ff7279b: **1,318 passed, 3 xfailed** (PG6); its `rtl` job was skipped (a
push), so the catalogue on the frozen RTL waits for master's nightly
`protocols` run (PG7).

**From a clean machine** (QA's clean-machine test, run 51515502345, ubuntu:24.04,
master e1bffc6, Q-009 item 3): `pytest tools/` **2,263 passed,
1,136 skipped in 40 min 48 s** (the README's "about 40 min on a GitHub runner"
holds); `cd test && make` **111 tests, 107 pass, 4 skip, 0 fail** in 38 min with
Ubuntu's Icarus 12.0 (same as the default build above). The pytest count is
master's, which has grown past ff7279b's 2,095 with the firmware session's tests.

**Formal on ff7279b** (`check` 51201942231, V10): every step passes:
pins, FIFO (prove and bmc), core (abc pdr, "Property proved"), crossbar
N = 2, 3, 8, lineage 0.7 against 0.6.1 (bmc and prove), the 256-word tile
equal to keyer-s0's with D-100's fix (5,724 of 5,724 points), the same
under D-100's assumption (bmc and prove), crossbar v2 with every enable 0
and its lineage (N = 2, 3, 8), capture and replay (prove and cover), and
twelve serializer tasks. One step printed "core equivalence skipped, no
git ref 'master' in this checkout": that run was a push to `h3`. The same
`src/` is now on master, so the next `check` on master runs it.

## Disagreements between files

| # | Fact | What each file says | Today | Note |
|---|---|---|---|---|
| D1 | program memory per tile | info:26 "512 words ... (one per tile)"; info:165 "253 of 256 words"; info:223 "all 256 program words"; info:289-290 117 + 139 = 256; info:83-84 373 entries (= 512 - 139); SUBMISSION:37-38 "256 words ... in an SRAM macro"; VERIFICATION:74 "the 256-word memory"; PROTOCOLS:8 "Words are of 256", :87 "512-word tile 0" | tile 0: 512 words; tiles 1, 2: 256 (`MEM512=1`); three SRAM instances | info.md contradicts itself; the write-up should say "512 words on tile 0, 256 on tiles 1 and 2" |
| D2 | the clock | info:199-203 "hardened at 60 MHz ... the default everywhere"; SUBMISSION:41 "signed off at 50 MHz"; README:41 `usb_ls_device.s` "(clock 48 MHz)", `eth_10bt_tx.s` "(clock 40 MHz)"; VERIFICATION:647-648 recordings at 50 MHz (48 for USB); VERIFICATION:618-621 timing figures at the old clocks | chip: 60 MHz (`CLOCK_PERIOD` 16.667, gds 50219179772); firmware default 60 MHz; the cocotb suite still assembles at 50 MHz (`test/test.py:40`) and the sigrok recordings are at 50 MHz | "the default everywhere" is not true of the test bench |
| D3 | number of verification layers | SUBMISSION:98 "Nine layers"; VERIFICATION:20-31 ten layers, plus 6a and 6b | 10 (+2) | |
| D4 | which protocols exist | README:11 and SUBMISSION:22-24, 164-165: nine protocols; README:41, VERIFICATION:24, SUBMISSION:105: twelve programs; PROTOCOLS: 12 before the catalogue (CAN 2.0A among them) + 105 judged passes | 123 `.s` files on s3b | CAN is in PROTOCOLS:22 and the sigrok `can_pair` case but not in README, info.md or SUBMISSION |
| D5 | which hardening run the numbers come from | SUBMISSION:5 run 43237692551 (2026-11-12); SUBMISSION:43 run 48881681070; SUBMISSION:148 "The last run (43237692551)" | s3b: 50219179772 | |
| D6 | default I2C bus speed | info:331-332 "Without -D (200 at 60 MHz) the bus runs at about 80 kHz"; `fw/i2c_master.s:23-24` "about 96 and 97 kHz" | `tools/test_fw.py` asserts 90 < f <= 100 kHz at I2C_Q 200 / 60 MHz, and passes | not one of the five files on the other side, but it is the reproducer's source |
| D7 | ISA version shown by the self-test | info:226 "ISA version 3" | `src/keyer_isa.vh`: 4 | |
| D8 | number of front-end registers | info:38 "adds four SPI registers" vs info:40-49, which lists six (0x70 to 0x75) | six | wording inside one file |
| D9 | mutation figures vs the RTL they describe | VERIFICATION:29, 546-575 and SUBMISSION:132-138, 171-172 present 2,118 / 2,021 / 97 as the suite's score | `docs/mutation_full.jsonl` is the campaign on master 7c6629b (2026-12-11, before 8x4); s3b's RTL has 2,259 mutants in the default files (+367 in tile/front/xbar) | the campaign on s3b (50898517842) is running |
| D10 | HDCP and the protocol count | ff7279b (master, the frozen tree): PROTOCOLS T27 `hdcp` **pass**, judge `tools/judges/test_judge_hdcp.py` present, FACTORY tier 2 57 pass, 0 fail; fw 62c083c: `hdcp` **fail** ("other": the specification says implementing it needs a licence from Digital Content Protection LLC, so the firmware and judge are out of the entry), judge removed, 59 pass, 1 fail; README (readme fde73b6) Limitations: "HDCP failed" | depends on which fw commit the new repo takes | the README's protocol counts and its HDCP line must come from the same commit; on master today the README's HDCP line is wrong, and the licence reason means master's HDCP files may need to leave before the repo move (the firmware session's and Ahan's call, not QA's) |

## Needs a cloud run

Grouped so that one workflow run per group settles them. Times are from the
CI runs named, on GitHub's `ubuntu-24.04` runners.

**A. `check` on s3b** (`bash scripts/check_all.sh`; about 3 h 50 min to 4 h:
50249006939 took 3 h 52, master's 50564377851 4 h 01; run 50898529397 on
00a4941 is in progress). Settles V2 (time), V3 (pass counts: dba5226 gave
1,638 passed, 526 skipped in 41 min; 00a4941 has more files), V10, V11 and
V15-V16 times as CI times, I3, I8, I9, I11. Steps inside it that are long:
pytest `tools/` (41 to 60 min), three cocotb suites (about 40 min each),
`lineage_s1.sh all` (460 s), `legacy_s0/equiv.sh` (1,098 s).

**B. `protocols` on fw** (job `judges`, 31 min in 50897726505; 50904090317
on bd02148 in progress). Settles PG6 for `amulet_ascii`.

**C. `protocols` by workflow_dispatch, job `rtl`** (78 min in 50782966348):
once on **fw** (T58 `eeprom93xx`, T59 `mlx90614`, T60 `amulet_ascii`) and
once on **s3b** (the whole catalogue on the hardware candidate's RTL, which
has never had it). Settles PG7.

**D. `mutation` on s3b** (16 shards; the last full campaign took 2 h 11 min;
since BUGS 130 a shared baseline of up to 7,200 s per check runs first;
50898517842 in progress). Then, locally or in a job:
`python3 tools/mutate.py prove-equivalents docs/mutation_full.jsonl --engine pdr,scorr2 --timeout 300`
(up to 300 s per row). Settles V23, V30, V32, S12, D9.

**E. `gds` by hand on the exact submission commit** (2 h 20 min for
50219179772), then `python3 scripts/gds_report.py RUN_ID` (downloads about
300 MB of `GDS_logs`) for cells, area, slack and wire length, then
`pdn_check` on that run (adds its id to `scripts/pdn_check_runs.json`).
The `gl_test` job of the same run gives V17. Settles S3, S4, S6, S7, V18,
V22 on the submitted commit.

**F. Small cocotb runs** (minutes each; can ride in the same job as A):
- `cd test && make COCOTB_TEST_FILTER=test_host_capture_decode_i2c` with the
  listing printed (the test does not print it): I27.
- the I2C_Q = 30 / 36 SCL rates of I28 need a measurement first (none
  exists): e.g. extend `test_i2c_master_standard_mode_at_clk_hz` to
  I2C_Q 30 and 36 at 50 and 60 MHz.
- a host-SPI test at SCK = clk/8 exactly (I14), and tests that print the
  limits of I17 and the USB response window of I18 at 60 MHz.

**G. `fpga`** (workflow_dispatch; no run found): `bash fpga/alhambra2/sim.sh`
for the FPGA half of layer 7 (V:28).

Formal proof times on a laptop (V11, V16) are machine-dependent; either
re-time them on the Mac that wrote them or replace them with CI times
from A.

**Where the batch stands** (2026-12-21, 22:00 UTC). QA starts no copy
of a run another session already has going; it reads their results into
the rows above when they finish.

| Group | Run | Branch, tree | State |
|---|---|---|---|
| A `check` | 50898529397 (hardware session) | s3b 00a4941 | in progress |
| B `protocols` judges | 50904090317 (firmware session) | fw | in progress |
| C `protocols` rtl, candidate | 50908695029 (QA, dispatched) | qa: `src/` = s3b's (tree 926914b9), judges as at s3b | done: `rtl` 104/104 pass, `judges` 1,321 passed |
| C `protocols` rtl, fw | none yet | fw (master's RTL) | the firmware session's nightly runs it |
| D `mutation` | 50898517842 (hardware session) | s3b | in progress |
| E `gds` on the submission commit | none | the commit is not chosen yet | hardware session, before submission |
| F small cocotb runs | none | | QA, after A |
| G `fpga` | none | | no run of the workflow exists |
