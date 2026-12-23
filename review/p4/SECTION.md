## 4. Reading as a judge

Read 2026-12-23 as a judge with twenty minutes would: someone who knows
digital design, wire protocols and Tiny Tapeout, has never seen this
repository, and checks a handful of claims. Nothing in the project was
changed. Files of this part: `review/p4/` (this section, two checking
scripts, five assembly snippets, and `dayone_info.log`, the output of the
datasheet replay of 4.3).

**What was read, and at which commit.**

| Document | Ref | Note |
|---|---|---|
| README draft | `origin/readme` fde73b6, `README.md` (171 lines) | master's README (102 lines) and `origin/fw`'s (113 lines) are two other texts; three READMEs exist today |
| Datasheet | `docs/info.md`, blob aafa080 | the same blob on master, `keyer-s5`, `origin/readme`, `origin/fw`, `origin/qa` |
| ISA reference | `docs/isa.md`, blob c306c80 | the same blob on all five refs |
| Quickstart | `origin/fw` c622f4d: `tools/quickstart.py`, `tools/test_quickstart.py` | presented only in `origin/fw:README.md:23-32`; not in `info.md`, `DAY_ONE.md`, `BENCH.md` or the `readme` draft |

`git rev-parse --short origin/readme:README.md keyer-s5:docs/info.md origin/fw:docs/info.md keyer-s5:docs/isa.md origin/fw:docs/isa.md`
prints `9081ff4 aafa080 aafa080 c306c80 c306c80`.

**Count.** About 165 claims of fact were checked against the repository
(README draft about 45, `info.md` about 75, `isa.md` about 35, the
quickstart about 10). About 125 hold. 41 findings follow: 26 in the main
table, 15 minor. What held is listed after the findings, so the table is
not read as the whole picture.

**Conventions for the commands.** Run from the repository root. `$T5` and
`$TF` are scratch copies of the frozen tree and of the firmware branch:
`mkdir -p $T5 $TF && git archive keyer-s5 | tar -x -C $T5 && git archive origin/fw | tar -x -C $TF`.
The "Cmd" column names a reproducer in section 4.2, which gives the
command and what it printed here.

### 4.1 Findings, most serious first

Severity: **Wrong** (the repository contradicts it), **Unbacked** (nothing
in the repository shows it), **Misleading** (true in a sense a judge will
not take it in), **Missing**, **Unclear**, **Minor**. `R:` is
`origin/readme:README.md`, `I:` is `docs/info.md`, `A:` is `docs/isa.md`.

| # | Severity | Where | Claim (quoted) | What the evidence says | Cmd | Fix, one line |
|---|---|---|---|---|---|---|
| 1 | Missing | R:6, R:140, R:53-118 | "[First paragraph: Ahan writes this.]" | The draft is not finished. The two paragraphs a judge reads first (what Keyer is and why; how it was made and how AI was used, which the post asks for, FACTS C6) are placeholders, and eight `[re-count]` marks stand where the utilisation, the protocol counts, the test count, the fuzz cycles and the mutation result go. QA's re-count on the frozen tree has seven of the eight (75.9 %; 103 protocols at `keyer-s5` or 105 on `fw`; 57 or 59 of tier 2; 111 cocotb tests in 21 modules; 7.75 billion cycles; 35 of 106 at gate level). The mutation figure is not counted yet. | K1 | Fill from `origin/qa:docs/NUMBERS.md`, "Re-count on the frozen tree"; decide which `fw` commit ships before filling the protocol counts. |
| 2 | Wrong | R:125-126 | "HDCP failed its hidden tier 2 test and was withdrawn." | It passed its hidden test, 17 of 17 on the first hand-in. It was withdrawn because the HDCP specification says implementing it needs a licence (`origin/fw:docs/PROTOCOLS.md:124`). On `origin/readme` and `keyer-s5` the row still says `pass` and `fw/hdcp.s` and its judge are still in the tree, so on the branch the sentence sits on it is wrong twice. | K2 | "One protocol withdrawn: HDCP passed its test and was taken out because its specification requires a licence." Ship a tree without `fw/hdcp.s` and `tools/judges/test_judge_hdcp.py`. |
| 3 | Wrong | R:127-129 | "No CRC hardware. ... CRCs are left to the firmware." | The serializer computes CRC-5 (receive), CRC-16 and CRC-32 in hardware and appends the CRC to a frame (`src/keyer_ser.v:126-256`; `I:129-134` says so). What was dropped (D-101 2) is a separate CRC unit that firmware could use for other polynomials. The README's own "Limitations" undersells the chip and contradicts the datasheet. | K3 | "No general CRC unit: the serializer does USB's CRC-5 and CRC-16 and Ethernet's CRC-32 for its own frames; every other CRC (CAN's CRC-15, 1-Wire, ...) is computed in firmware." |
| 4 | Wrong | I:71-75, R:38-40 | "flips a UART bit or NACKs an I2C byte" | Both sentences give the I2C NACK as a result of pass-through inversion. The repository's own fault matrix rules that out: "the pass-through drives push-pull and carries one direction, so it cannot sit in-line between two ends that both drive" (`docs/faults.md:56-60`), and lists the I2C controller as n/a. The NACK that is tested (`tools/test_fw_xbar_v2.py:225`) is a third tile on a shared wired-AND bus that holds SDA low through the first address bit (`fw/i2c_meddle.s:8-12`): the target misreads the address, and it works only for addresses from 0x40 up. | K4 | Keep "flips a UART bit" for pass-through; give the I2C case its own sentence under the shared-bus bullet, with the address limit. |
| 5 | Wrong | I:202 | "automatic retransmission, error counters and bus-off" | `fw/can.s:36-38` (the same on `origin/fw`): "Not implemented: remote frames ..., overload frames, error frames for CRC errors ..., error counters and bus-off." The row also omits that the node runs at 250 kbit/s only ("the fastest standard rate that fits", `fw/can.s:30-31`), does not resynchronise inside a frame (clocks must agree to about 0.1 %, `fw/can.s:32-35`), and is exactly 256 words. | K5 | Replace with what the header says: "active error flag; no error counters, bus-off, remote or overload frames; 250 kbit/s; hard sync only". |
| 6 | Wrong | A:1, A:3, A:23, A:210, A:259, A:334-358, A:366-372 | "Keyer ISA, version 0.3 (draft, not yet frozen)" | The chip is frozen, the encoding table says version 4, and the contract is at 0.14.1. The document describes one 512-word core: the word "tile" does not occur in it. Two of the chip's three cores are ISA version 3 with 256 words, an 8-bit PC, `JMPR rs[7:0]` and two-byte `CAP_BUF`/`REP_BUF` (SEMANTICS 19, lines 1500-1512); isa.md gives the 512-word values only ("256 before ISA version 4" reads as history). Section 7 still lists "Open questions before freezing v1.0" (`DELAY` semantics, a `WTA` instruction). | K6 | Retitle "ISA version 4 (tile 0) and 3 (tiles 1 and 2), frozen"; add a four-line table of what differs per tile; delete section 7. |
| 7 | Wrong | I:164 | "The full map is in `docs/isa.md` section 6." | isa.md section 6 ends at 0x16. The six front-end registers (CORESEL 0x70 to LOOP 0x75), without which a host cannot reach tiles 1 and 2, pass a pin through or loop one back, are in `info.md` (prose) and SEMANTICS 16.2 and 18 only. | K6 | Add 0x70-0x75 to isa.md's table, or point at SEMANTICS 16.2 and 18. |
| 8 | Wrong | `origin/fw:tools/quickstart.py:61,337`; `origin/fw:README.md:23-29` | "Try it in one minute, with Python alone" | Both commands work as printed (2.6 s and 5.7 s, Python 3.9.6, nothing installed). But they run the model at 12 MHz, not the chip's 60 MHz, and nothing in the README says so. At the chip's clock the headline demo fails: `quickstart.py flip --clock 60e6` exits 2 with "tile 1 did not land the flip at (39703, 521) (got (39704, 522))". The bit period is 521 cycles (odd) and a thread acts every 2 cycles, so the flip is one cycle late and one cycle long; the script demands an exact match. Its comment (line 337) says the offsets were "measured ... at 12 and 60 MHz". `tools/test_quickstart.py` never runs 60 MHz. 50 MHz works (434 cycles, even). | K7 | Accept a flip within one slot (2 cycles) of the bit, default to 60 MHz or say why 12, and add a 60 MHz case to the test. |
| 9 | Wrong | I:224-226 (and master `README.md:81-82`) | "bounds, for every timed wait of every program" | On the frozen tree the checker exits 1 on three of 123 programs: `i2c_slave.s`, `usb_hid_keyboard.s` and `usb_ls_device.s` (computed jumps it cannot bound); two of them are in the datasheet's own firmware table. On `origin/fw` all 129 exit 0, because 38 programs carry 77 `; timing:` waivers: a written reason stands in for the bound, and four computed jumps are still reported "not bounded". | K8 | "bounds every timed wait it can follow; N waits carry a written waiver with a test (list)"; merge `fw`'s waivers before quoting the claim. |
| 10 | Misleading | R:28-30, I:39-41 | "Every instruction takes exactly one slot of its thread" | isa.md:14-17 says the opposite for 24 of the 98 instructions: the waits, FIFO and serializer transfers and `WAITD` hold the thread until their condition is met, and `DELAY n` takes 1 + n slots. "No stalls" also has one exception in the contract (a thread started in a cycle whose fetch an engine used first executes two cycles later, SEMANTICS 2.1). | K9 | "Every instruction that does not wait takes exactly one slot; a wait takes a whole number of slots and nothing else can delay a thread." |
| 11 | Misleading | I:51-53 | "the pad can never be driven high (proved formally)" | True of a tile's pin unit. At the pad it has an exception the sentence does not give: a `uio` pin with pass-through enabled is driven push-pull with the source's level whatever its mode (`src/keyer_xbar.v:84`, `uio_oe = thru or ...`; SEMANTICS 18.2 and 18.4: "a `uio` pad driven high has exactly one owner or is passed through"). "Safe by construction" holds only while the host leaves PASS off for that pin. | K10 | Add "unless the host passes another pin through to it (PASS)". |
| 12 | Misleading | R:48-50, I:144-148, I:208-209 | "Tile 0 receives a 10BASE-T frame ... into program memory" | Four limits are not in either document. (a) A frame must fit the words left after the firmware, one word a byte: at most 454 bytes with the 58-word echo program (the test uses 448); a standard frame is up to 1518, and a longer one "is not echoed" (`fw/eth_10bt_echo.s:22-26`). (b) Every 802.3 figure the firmware and its model use is unverified against the standard: 11 of the 14 E rows of FACTS say "unverified", and both firmware headers say "UNVERIFIED ... could not be fetched"; CLAUDE.md requires the file that uses such a fact to say so, and info.md does not. (c) At 60 MHz the link pulse is 67 ns, "short of the nominal 100 ns" (`fw/eth_10bt_tx.s:21-23`). (d) No figure is given for the clock offset or jitter the receiver tolerates. The comparator, line driver and magnetics are outside the chip (info.md says so at lines 208 and 462; the README says only "through a comparator"). | K11 | State all four next to the claim; call it "10BASE-T line coding, frames up to 454 bytes, simulated against our own model of 802.3". |
| 13 | Unbacked | R:90-94 | "protocols pass hidden tests (judges) written from the protocol" | The sentence cannot be evaluated as written. "Hidden" (hidden from the agent that wrote the firmware, not from the reader: the tests are in `tools/judges/`), "judges" (also the reader's own title), "tier 1 pool" (the 45 sigrok decoders that read logic lines and pass six rules; 23 excluded, `docs/heldout.md:82-108`) and "tier 2" (sigrok's stacked decoders: device and upper-layer protocols on top of UART, SPI, I2C, 1-Wire, `docs/catalogue.md:202-206`) are not defined and not linked. So 59 of the "105 protocols" are layers above a wire protocol the chip already had. Where they passed is not said: on the Python model at 60 and 50 MHz; on the RTL, 26 of the 45 tier 1 rows and 38 tier 2 rows ran with the clock set below 60 MHz. "Pre-registered" rests on push times in the private repository, which the cleaned-up release will not show. | K12 | Three sentences with links: what the pool is and what was excluded, what tier 2 is, where each pass was run; count the tiers separately in the headline. |
| 14 | Wrong | I:259-260; `docs/VERIFICATION.md:864-868`; `docs/SUBMISSION.md:213,259` against R:111-114 | "No board has run the chip yet (DECISIONS D-035)" | The four documents disagree. The README draft says the demo ran on a Tang Primer 25K with the single-tile chip; `docs/BENCH.md` is that bench and `WORKLOG.md:847-866` records the evening ("On the bench: `selftest passed, ISA version 3`"). VERIFICATION says "no firmware has run against hardware and no hardware bring-up is planned" and SUBMISSION says "No board has run the design". The FPGA run is real evidence (at 50 MHz, one tile) and the README mentions it only under Limitations, with no link to BENCH.md. | K13 | One sentence everywhere: "run on an FPGA (Tang Primer 25K, one tile, 50 MHz, docs/BENCH.md); the three-tile chip and silicon: not yet." |
| 15 | Misleading | R:97-99 | "Formal proofs cover the FIFO, the pin unit, the core, ..." | For the core the proofs are of the timer, the control rules and the thread select (`docs/VERIFICATION.md:31`; info.md:226-228 says "the core's timer and control rules"). The datapath and the instruction semantics are not proved, and "the host interface and the top level have no formal properties" (`docs/VERIFICATION.md:869-870`). | K14 | Use info.md's wording, and name what has no proof. |
| 16 | Misleading | R:37-38, I:71-72 | "with exactly two clocks of latency" | Exact in the cycle model. For a real, asynchronous edge it is 1 to 2 clock periods (16.7 to 33.3 ns, mean 24.9) plus the pads, as `origin/fw:docs/LATENCY.md` measures on the RTL; the signal is re-sampled at 60 MHz, so every passed edge carries up to 16.7 ns of jitter. The documents give no highest rate a passed signal survives, and do not say the pass-through is one-directional and push-pull. | K15 | "re-sampled at 60 MHz: 1 to 2 clocks behind the input (17 to 33 ns), one direction, push-pull"; link LATENCY.md once it is merged. |
| 17 | Missing | README, info.md | (no table of rates) | The post names "common UART rates, SPI modes 0-3, I2C at 100 and 400 kHz" as a good target (FACTS C17). The datasheet shows I2C at 90 to 100 kHz only (no 400 kHz figure: the number does not occur in info.md), bit-banged SPI in mode 0 only, at most clk/20 to clk/30 (2 to 3 MHz), with other modes only on tile 0's serializer, CAN at one unstated rate, and no UART range. A judge's first question, "which protocols, how fast, against what the standard asks", has no one place that answers it. | K16 | One table: protocol, role, rate at 60 MHz, the standard's rate, the test that shows it. |
| 18 | Unbacked | A:302-304 | "F / 4 = 15 Mbit/s at 60 MHz" | `WRC` + `WAITD 1` alone sends no data: each bit must first be shifted into C. The repository's own timing check rejects the shortest data loop (`SHR`, `WRC`, `WAITD 1`, `DJNZ`) at a period of 4 cycles: "LATE ... 4 slots of 2". A loop reaches F / 8 = 7.5 Mbit/s; unrolled (three slots a bit) F / 6 = 10 Mbit/s. No test runs 15 Mbit/s. | K17 | "7.5 Mbit/s in a loop, 10 Mbit/s unrolled", or show the program that does 15. |
| 19 | Wrong | `info.yaml:6` | "Two-thread pin-oriented CPU that bit-bangs UART, SPI, I2C" | This is the line Tiny Tapeout shows in its index. The chip is three such CPUs with a crossbar, capture and a serializer. `info.yaml` is in the frozen set (a change starts a `gds` run), so this is a candidate for the next layout run, not a docs edit. | K18 | Change it in the same commit as any other change that re-hardens. |
| 20 | Unbacked | R:85-89, R:1, R:148 | "The frozen commit's evidence run meets setup and hold" | The claims are true of run 51012864700 (setup +9.517 / +7.617 / +2.079 ns, hold +0.053 / +0.223 / +0.498 ns, 0 slew, 0 cap, LVS 0, precheck 10 of 10). But the README names no run; that run was on `h3` 384d9a0 (same `src/` tree as the frozen commit) in the private repository; and the badges and the `gds` link point at the Actions of whatever repository the README is in. A judge in the new repository sees that repository's runs only. D-101 6 already says so ("Nothing in the new repo claims evidence that only the old repo can show"). | K19 | Name the run and its commit; run `gds`, `check` and `test` in the public repository on the submitted commit before the README says "meets". |
| 21 | Missing | R:130-134; root of the tree | "Power-grid evidence is our own." | Two files at the repository root are not this project's: `librelane_plugin_sram_pdn.py` and `odb_stripes.py` come from Tiny Tapeout's SRAM example and say in their headers that they derive from another entrant's repository (Apache-2.0). `docs/AREA.md:12-17` says the first block dimensions were taken from another entrant's published notes. Neither is in the README, which says only that the evidence is "our own". The headers attribute correctly; a judge who finds them unannounced will wonder what else was borrowed. (Only this repository's own headers were read.) | K20 | One line under "How it was made": what is third-party, from where, under what licence. |
| 22 | Unclear | R:23 and R:26; I:10; R:90 | "three small processors (tiles)" two lines after "in 8x4 tiles" | "Tile" is Tiny Tapeout's unit of area and Keyer's name for a core, in adjacent sentences; the quickstart says "core" and has to explain ("a tile is one of the chip's three cores"). "Judge" is both a hidden test and the reader. Project-internal names appear undefined in judge-facing text: "tag `keyer-s0`" (R:33, R:99, I:30), "section 19", seven DECISIONS numbers in the datasheet, "evidence run", "tier 1 pool", "slot" (defined only in isa.md). | K21 | Call the processors "cores" everywhere; call the tests "hidden tests"; move tag names and decision numbers to VERIFICATION.md. |
| 23 | Unclear | R:31-32, I:11 | "on the chip's 24 pins" | 24 pin numbers exist; five belong to the host interface (SCK, MOSI, CS_n, MISO, IRQ). Firmware has 19: 8 bidirectional, 5 input-only, 6 output-only (`info.yaml`, I:179-185; NUMBERS R4 has the same caveat). | K22 | "19 pins for firmware (8 bidirectional, 5 inputs, 6 outputs) beside the 5 of the host SPI". |
| 24 | Unclear | R:41-43 | "record its pins as timestamped entries in program memory" | Four pins of one group at a time; at most 511 entries (255 on tiles 1 and 2) less the firmware's words; the engine needs the memory port in the slots of a thread that is not running, so a tile running two threads cannot capture ("capture overflows after two queued entries", `docs/CAPTURE.md`); a gap over 4095 cycles (68 us) costs an entry, so a 9600-baud line uses one per bit. | K23 | "four pins at a time, up to 511 edges, on a tile with one thread free". |
| 25 | Missing | R:60-81 | "In simulation, with Python 3, Icarus Verilog and cocotb" | No time and no versions. `python3 -m pytest tools/ -q` took 41 min on CI and `check_all.sh` about four hours (`docs/VERIFICATION.md:17-20`); the README gives both as if they were quick. The Python version is not stated (CI uses 3.11 and 3.12, `docs/SETUP.md` 3.13; the suite does collect on macOS's 3.9.6: 3,047 tests in 3.4 s). `tools/dayone/run.py` needs the `micropython` binary. `docs/SETUP.md` is not linked. The one path that does take a minute, `origin/fw`'s quickstart, is not in this draft. | K24 | Put the quickstart first; give each other command its time and its prerequisites; link SETUP.md. |
| 26 | Wrong | `docs/VERIFICATION.md:874-877`; `docs/AREA.md:7-8`; `docs/SUBMISSION.md:3-8` (all linked from R:104, R:148, R:153) | "its evidence runs ... are pending" | The three documents the README sends a judge to are behind the freeze: VERIFICATION says the H3 fix's runs are pending (they ran: 51012864700) and gives s3b's counts; AREA's opening paragraph says "The merged design uses 21.3%" (it is 75.9 %); SUBMISSION quotes run 50219179772. | K25 | One truth pass on the frozen tree after the README's numbers are filled. |

**Minor (15).**

| # | Where | What | Cmd |
|---|---|---|---|
| m1 | A:14-17, A:71-74, I:95-98 | isa.md's list of blocking instructions omits the ten serializer ones (`SERTX` ... `SERIC`). "Every blocking instruction has a timeout form" is false for `WAITD`, `DELAY`, `SERI` and `SERIC`; info.md's "every ... serializer wait has a timeout form" misses `SERI`/`SERIC`. | K6 |
| m2 | A:193-206 | The assembler's alias `JR` (= `RET`) is not documented; the other four aliases are. | K6 |
| m3 | R:10-17 | The README's source carries working comments (`<!-- AHAN: ... -->`, `<!-- N:R1, R2 -->`) and cites `docs/NUMBERS.md`, which is not in the tree (it is on `qa` only). Anyone who opens the raw file sees them. | K26 |
| m4 | I:277-280 | "one board measured +92 ppm. 10BASE-T asks for tighter than that (... +-100 ppm)": +92 is inside +-100. The point (other boards will differ) is in FACTS C15, not in the sentence. | `sed -n 277,280p docs/info.md` |
| m5 | A:288-291 against I:376-378 | isa.md: "The bit edge lands on the timer tick". info.md's own capture shows bits of 520 or 522 cycles for a period of 521: with an odd period the edge moves to the thread's next slot. isa.md should say "within one cycle". | `sed -n 376,378p docs/info.md` |
| m6 | R:160, I:189-190 | "Every file takes its clock from `CLK_HZ`": 4 of the 123 files define none (`capture_demo.s`, `i2c_meddle.s`, `spi_ser_master.s`, `spi_slave.s`; they are clock-independent). | K27 |
| m7 | R:27-28, I:43-44 | "98 instructions in one 16-bit format": the width is one, the formats are sixteen (isa.md section 3). The 98 counts ten timeout forms and eight branch conditions as instructions. Say "98 mnemonics, all 16 bits wide". | K6 |
| m8 | I:212-213 | "lists every protocol written for the chip": eight firmware files are not in PROTOCOLS.md, among them `eth_10bt_echo.s` (the 10BASE-T receive the README headlines) and `spi_ser_master.s`. | K28 |
| m9 | I:30-34, I:48-50, I:228-230 | The datasheet is 4,431 words, and proof lineage (which tile equals which tag under which decision) sits in "How it works". A user of the chip needs none of it; it hides the three sentences that say what the chip is. | `wc -w docs/info.md` |
| m10 | I:395-397, I:408 | Step 5 records 0x75 entries at word 0x8B: the layout for a 256-word tile, on tile 0, which has 373 words free. Harmless; a reader checking 139 + 117 = 256 will ask why. | - |
| m11 | `origin/fw:README.md:31-32` | The playground: "then serve `site/`" gives no command, and the page loads Pyodide from a CDN, so it needs a network. `python3 tools/playground.py build` works (27 entries, 0.5 s). Not opened in a browser here. | K7 |
| m12 | `origin/fw:tools/quickstart.py` | Each run writes `keyer_quickstart[_flip].vcd` into the current directory, the repository root as the README has it; `.gitignore` covers `test/*.vcd` only, so a judge's clone turns dirty. | K7 |
| m13 | I:149-152, R:46-47 | "15 MHz at T = 2", "a fast SPI master": MISO timing rests on the pad round trip, which FACTS C24 records as an estimate ("these aren't measured numbers"). | `grep -n "^. C24 " docs/FACTS.md` |
| m14 | R:8 | "a cleaned-up release of a private development repository": the documents lean on tags (`keyer-s0`), DECISIONS numbers and run ids. Each must exist in the release or the sentence that cites it has no evidence. | - |
| m15 | R:155-164 | The layout table omits `fpga/`, `synth/`, `scripts/` and `docs/BENCH.md`, `docs/heldout.md`, `docs/catalogue.md`, `docs/faults.md`: the evidence for the FPGA demo, the protocol pool and the bit-flip matrix is not reachable from the README. | K26 |

### 4.2 Reproducers (command, and what it printed here)

```
K1  git show origin/readme:README.md | grep -n 're-count\]\*\*\|writes this'
      -> 10 lines: 6, 53, 88, 90, 92, 97, 100, 102, 118, 140
    git show origin/qa:docs/NUMBERS.md | sed -n '/^## Re-count on the frozen tree/,/^## Disagreements/p'
      -> the table of values, row by row; "Not yet counted" for mutation

K2  git show origin/fw:docs/PROTOCOLS.md | grep -n hdcp | cut -c1-330
      -> 124: ... fail | other: the HDCP specification says implementing it requires a licence ...
         (F-013; it had passed 17 of 17 on hand-in 1) | (removed, F-013) ...
    git ls-tree --name-only origin/readme fw/ tools/judges/ | grep hdcp
      -> fw/hdcp.s   tools/judges/test_judge_hdcp.py
    git show origin/readme:docs/PROTOCOLS.md | grep -c 'hdcp. | .i2c. | pass'      -> 1

K3  grep -n -i crc src/keyer_ser.v | head -12
      -> 7: "CRC-5 (receive) and CRC-16 / CRC-32"; 126: reg [31:0] crc_m; 127: reg [4:0] crc5;
         161: poly_m = crc32 ? 32'hEDB88320 : 32'h0000A001; ...
    sed -n 129,134p docs/info.md      -> "... CRC-5 (receive check), CRC-16 and CRC-32 ... the engine appends the CRC"

K4  sed -n 56,60p docs/faults.md
      -> "2. Shared lines are not applicable. ... the pass-through drives push-pull and carries
         one direction, so it cannot sit in-line between two ends that both drive"
    sed -n 1,12p fw/i2c_meddle.s
      -> "A third core on a shared I2C bus ... MODE 1, NACK: holds SDA low through the first
         address bit. The master sends that bit as 1 (every 7-bit address from 0x40 up) ..."
    grep -n "i2c_master" docs/faults.md     -> 261: | I2C controller (`fw/i2c_master.s`) | - | n/a | ... (rule 2) |

K5  sed -n 36,38p fw/can.s ; git show origin/fw:fw/can.s | sed -n 36,38p
      -> "; Not implemented: remote frames ..., overload frames, error frames for CRC errors
         (the receiver withholds the ACK instead), error counters and bus-off."   (both refs)
    python3 tools/keyerasm.py fw/can.s -o /dev/null | head -1     -> 256 words (50% of 512)

K6  python3 review/p4/check_isa_md.py
      -> keyer_isa.py: 98 instructions, 5 aliases
         isa.md section 4: 102 mnemonics found
         in the table, not in isa.md : []
         aliases not in isa.md       : ['JR']
         in isa.md, not in the table : []
         sub-opcode/blocking mismatches: 0
         blocking in the table (24): DELAY POP POPT PUSH PUSHT SERI SERIC SERRX SERRXT SERTX
           SERTXC SERTXCT SERTXT SERWT SERWTT WAITD WT0 WT0T WT1 WT1T WTF WTFT WTR WTRT
         blocking instructions section 1 does not name: ['SERI', 'SERIC', 'SERRX', 'SERRXT',
           'SERTX', 'SERTXC', 'SERTXCT', 'SERTXT', 'SERWT', 'SERWTT']
         ISA_VERSION in the table: 4 | isa.md title: # Keyer ISA, version 0.3 (draft, not yet frozen)
    grep -c -i tile docs/isa.md              -> 0
    grep -c "0x7[0-5]" docs/isa.md           -> 0
    sed -n 1500,1512p docs/SEMANTICS.md      -> the 256-word tile: 8-bit PC, JMPR rs[7:0], two-byte CAP_BUF, ID byte 3
    sed -n 366,372p docs/isa.md              -> "## 7. Open questions before freezing v1.0" and four open items

K7  see the walk-through, section 4.3

K8  cd $T5 && for f in fw/*.s; do python3 tools/keyerasm.py $f --check-timing -o /dev/null >/dev/null 2>&1 || echo $f; done
      -> fw/i2c_slave.s  fw/usb_hid_keyboard.s  fw/usb_ls_device.s      (3 of 123 exit 1)
    cd $T5 && python3 tools/keyerasm.py fw/usb_ls_device.s --check-timing -o /dev/null | head -1
      -> usb_ls_device.s: 3 WAITD checked, 2 faults (2 computed jumps, 2 not bounded)
    cd $TF && (same loop)                    -> nothing (129 of 129 exit 0)
    cd $TF && grep -l '; timing:' fw/*.s | wc -l ; cat fw/*.s | grep -c '; timing:'    -> 38 ; 77
    cd $TF && python3 tools/keyerasm.py fw/usb_ls_device.s --check-timing -o /dev/null | head -1
      -> usb_ls_device.s: 3 WAITD checked, 0 faults (2 computed jumps, 2 not bounded)

K9  sed -n 14,18p docs/isa.md      -> "Every instruction completes in exactly one slot, except the blocking instructions ..."
    (the count of 24 blocking instructions is K6's)

K10 sed -n 84p src/keyer_xbar.v    -> assign uio_oe[p]  = thru | (multi ? |(o & oe & ~out) : |(o & oe));
    sed -n 1430,1433p docs/SEMANTICS.md   -> "`uio` p: `uio_oe[p] = 1` and `uio_out[p] = xs(c)[src] XOR b(c)`"

K11 sed -n 22,26p fw/eth_10bt_echo.s
      -> "CAP_BUF  base BUF, length LEN (at most the free words after this program; one word per
         byte, the FCS included) ... A frame longer than LEN bytes is not echoed."
    python3 tools/keyerasm.py fw/eth_10bt_echo.s -o /dev/null | head -1    -> 58 words   (512 - 58 = 454)
    grep -n "^LEN" tools/test_fw_eth_10bt_echo.py                          -> 35: LEN = 448
    grep '^| E[0-9]' docs/FACTS.md | grep -c unverified                    -> 11   (of 14 E rows)
    sed -n 3,6p fw/eth_10bt_tx.s     -> "The 802.3 figures in this header ... are UNVERIFIED against the standard"
    sed -n 21,23p fw/eth_10bt_tx.s   -> "the link pulse is then 4 cycles, 67 ns ... but short of the nominal 100 ns"

K12 sed -n 82,108p docs/heldout.md        -> the 23 excluded decoders and why (9 already in fw/, 3 over 8 pins, 2 by rate, ...)
    sed -n 202,206p docs/catalogue.md     -> "Tier 2: the stacked decoders ... the device protocols over I2C, SPI and UART"
    git show origin/fw:docs/PROTOCOLS.md | awk -F'|' 'NR>=37 && NF>10 && $5 ~ /pass|fail/ {n++; if ($8 ~ /RTL [0-9]|250 kHz|RTL and bench/) m++} END {print n, m}'
      -> 45 26      (tier 1 rows; those whose RTL run used a clock below 60 MHz)
    git show origin/fw:docs/PROTOCOLS.md | awk -F'|' 'NR>=37 && NF>12 && $6 ~ /pass|fail/ {n++; if ($9 ~ /RTL [0-9]|250 kHz|RTL and bench/) m++} END {print n, m}'
      -> 61 38      (tier 2 rows and the HID row)
    git show origin/fw:docs/FACTORY.md | sed -n 28,35p     -> the one pass with a rate caveat: spdif, 46.9 kHz frames at 60 MHz

K13 grep -n "No board has run" docs/info.md docs/SUBMISSION.md     -> info.md:259, SUBMISSION.md:213, :259
    sed -n 864,868p docs/VERIFICATION.md      -> "no firmware has run against hardware and no hardware bring-up is planned (D-035)"
    sed -n 847,850p WORKLOG.md                -> "## 2026-12-14 (evening 1 on the bench, BENCH 2) ... On the bench: `selftest passed, ISA version 3`."
    sed -n 12,17p docs/BENCH.md               -> "The Dock runs the core on its 50 MHz crystal."

K14 sed -n 31p docs/VERIFICATION.md | cut -c1-200     -> "| 5 | Formal | ... | FIFO, pin unit, core (timer, control, thread select), ..."
    sed -n 869,870p docs/VERIFICATION.md              -> "The host interface and the top level have no formal properties"

K15 git show origin/fw:docs/LATENCY.md | sed -n 43,47p
      -> "| pad to pad, pass-through (ui7 to uio0) | 2 | 10,000: 2 cycles 10,000 | 1.0002, 1.9996, 1.4948, 0.2868 | 16.7, 33.3, 24.9, 4.8 |"
    git cat-file -e origin/readme:docs/LATENCY.md     -> fails: the page is on fw only

K16 grep -c 400 docs/info.md                 -> 0
    sed -n 21,24p fw/i2c_master.s            -> "Standard mode ... about 96 and 97 kHz; I2C_Q = 50 gives ~300 kHz at 60 MHz"
    sed -n 1p fw/spi_master.s ; sed -n 20p fw/spi_master.s
      -> "; SPI master, mode 0 (CPOL=0, CPHA=0), MSB first, one thread."  /  .assert SPI_HALF >= 10 ("SPI_HZ above clk / 20")
    grep -n "CAN_BPS" fw/can.s | head -1     -> .equ CAN_BPS, 250000   (not in info.md)

K17 python3 tools/keyerasm.py review/p4/snip/fast.s --check-timing -o /dev/null
      -> fast.s: 1 WAITD checked, 1 fault
           LATE               line 6 (waitd 1): 4 slots of 2, period 4, from line 6 (waitd 1)
    python3 tools/keyerasm.py review/p4/snip/fast2.s --check-timing -o /dev/null
      -> fast2.s: 2 WAITD checked, 0 faults     (WRC + WAITD 1 with no data shifted in: the only form that fits)

K18 grep -n description info.yaml    -> 6: description: "Two-thread pin-oriented CPU that bit-bangs UART, SPI, I2C and more ..."

K19 sed -n 980,994p docs/AREA.md     -> "Run 51012864700, 2026-12-22, commit 384d9a0 (`h3` ...)" and the figures quoted in the row
    python3 scripts/gds_report.py 51012864700 --dir $RUN      (the coordinator's copy of its output agrees: utilisation 75.9 %,
      setup +9.517 / +2.079 / +7.617, hold +0.053 / +0.498 / +0.223, LVS 0, max slew 0, max cap 0, precheck all pass)

K20 sed -n 5,6p librelane_plugin_sram_pdn.py ; sed -n 1p odb_stripes.py     -> the two attribution lines
    sed -n 12,17p docs/AREA.md                                             -> "taken from the published research notes of the parallel entry ..."
    git show origin/readme:README.md | grep -c -i "sram-example\|third"     -> 0

K21 git show origin/readme:README.md | sed -n 21,27p      -> "in 8x4 tiles" (line 23), "three small processors (tiles)" (line 26)
    grep -o 'D-[0-9]\{3\}' docs/info.md | wc -l ; grep -c keyer-s0 docs/info.md      -> 7 ; 2

K22 sed -n 179,185p docs/info.md ; sed -n 41,69p info.yaml     -> 8 uio, ui[2:0] host SPI, ui[7:3] inputs, uo[1:0] MISO and IRQ, uo[7:2] outputs

K23 sed -n 13,26p docs/CAPTURE.md ; sed -n 54,61p docs/CAPTURE.md
      -> one nibble of pins at a time; idle entries past 4095 cycles; "With both threads running, capture overflows after two queued entries"

K24 sed -n 16,20p docs/VERIFICATION.md       -> "about four hours on a GitHub runner ... its pytest step alone 41 min"
    cd $T5 && python3 -m pytest tools/ -q --collect-only -p no:cacheprovider | tail -1      -> 3047 tests collected in 3.39s   (Python 3.9.6)
    grep -n "python-version" .github/workflows/check.yaml .github/workflows/test.yaml       -> '3.12', '3.11'

K25 sed -n 874,877p docs/VERIFICATION.md ; sed -n 7,8p docs/AREA.md ; sed -n 3,8p docs/SUBMISSION.md

K26 python3 review/p4/check_paths.py origin/readme README.md
      -> README.md @ origin/readme: 49 distinct links/paths, 6 not found in the tree
         (five GitHub-relative badge and Actions links, and line 11: docs/NUMBERS.md)
    python3 review/p4/check_paths.py keyer-s5 docs/info.md docs/isa.md      -> 19 and 6 paths, 0 not found
    git show origin/readme:README.md | grep -c "fpga\|BENCH\|heldout\|catalogue\|faults\|SETUP"     -> 0

K27 cd $T5 && for f in fw/*.s; do grep -q -i -E '^\s*\.equ\s+CLK_HZ\s*,\s*60000000' $f || echo $f; done
      -> fw/capture_demo.s fw/i2c_meddle.s fw/spi_ser_master.s fw/spi_slave.s     (no CLK_HZ at all; the other 119 default to 60 MHz)

K28 cd $T5 && for f in fw/*.s; do b=$(basename $f .s); grep -q -- "$b" docs/PROTOCOLS.md || echo $b; done
      -> bitflip capture_demo eth_10bt_echo fault_at i2c_meddle melody song spi_ser_master
```

### 4.3 The quickstart, followed as a newcomer

From a clean copy of `origin/fw` (c622f4d) made with `git archive`, system
`python3` (3.9.6, `/usr/bin/python3`), no virtualenv, nothing installed for
it. The only instructions are `origin/fw:README.md:23-32`.

| Step | Command (in the copy's root) | Outcome |
|---|---|---|
| 1 | `python3 tools/quickstart.py` | exit 0 in 2.6 s. "Keyer quickstart: fw/uart.s on the three-core golden model, 12,000,000 Hz, 115200 baud (104 cycles a bit)"; the line decodes to 'Hello Keyer!'; core 2 received it; "OK"; writes `keyer_quickstart.vcd` (2.3 kB) in the current directory; prints the next command. |
| 2 | `python3 tools/quickstart.py flip` | exit 0 in 5.7 s. Flips the stop bit of byte 6 ('K'), draws the clean and the flipped frame as two rows of characters, "CAUGHT: core 2's receiver reported the corrupted byte to the host." Writes `keyer_quickstart_flip.vcd`. This is a good demo: three cores, the crossbar and the flip in one screen. |
| 3 | `python3 tools/quickstart.py flip --bit 3` | exit 0. 'Hello Ceyer!', "SILENT: the byte changed and nothing reported it", with the reason. Good. |
| 4 | `python3 tools/quickstart.py --clock 60e6` | exit 0 in 6.9 s; 73,772 cycles. |
| 5 | `python3 tools/quickstart.py flip --clock 60e6` | **exit 2**: "quickstart: tile 1 did not land the flip at (39703, 521) (got (39704, 522))". The chip's own clock, the flag the help text offers. Finding 8. |
| 6 | `python3 tools/quickstart.py flip --clock 50e6` | exit 0 in 13.3 s (434 cycles a bit, even). |
| 7 | `python3 tools/quickstart.py flip --clock 60e6 --baud 9600` | did not finish in 120 s; stopped by hand. No progress line while it runs. |
| 8 | `python3 tools/playground.py build` | exit 0 in 0.5 s, "27 entries -> site/playground/catalogue.json". "then serve `site/`": no command given; the page loads Pyodide from a CDN. Not opened in a browser here. |

What a newcomer is not told: why 12 MHz (the chip is 60); that "core" in the
output is "tile" in every other document; that the run is the Python model
and not the RTL (the first output line says "golden model", the README
says "the repository's own assembler and golden model", which is enough
for a reader who knows the term); that two `.vcd` files are left in the
repository root; how to open them (it names GTKWave and Surfer, which is
enough). Nothing failed for want of a package or a Python version.

For comparison, the `readme` draft's "How to try it" (R:60-81) on the
frozen tree: `python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing`
prints "uart.s: 4 WAITD checked, 0 faults" and four `ok` lines at once.
`python3 tools/dayone/run.py --check-doc docs/info.md` (MicroPython 1.29.0
from Homebrew) replays the datasheet's five steps against the model and
ends "5 steps, 92 s, PASS": every console block of info.md's "How to test"
matches what runs. The full `pytest tools/` and `cd test && make` were not
run (shared machine; CI times in K24).

### 4.4 What held

So the findings are read in proportion: these were checked and are right.

- **The ISA table.** All 98 mnemonics of isa.md section 4, their
  sub-opcodes and their blocking marks equal `tools/keyer_isa.py` (K6); the
  sixteen format rows of section 3 equal its `FIELDS`; the status word
  equals SEMANTICS 11; the 23 register addresses of section 6 equal
  `src/keyer_host.v:86-92`. The four recipes of section 5 assemble and pass
  the timing check as written (`review/p4/snip/uart_tx.s`, `rx.s`,
  `timeout.s`); 521 and 0.03 % are right.
- **The datasheet's numbers.** Word counts (uart 37, i2c_master 139,
  pca9571 56, usb_ls_device 253, eth_10bt_tx 88, eth_10bt_echo 58,
  spi_ser_master 28) by assembling each; `eth_10bt_tx.s` refuses 50 MHz
  with the message the datasheet describes; dividers 521 and 434; receiver
  entry 0x0F; USB 40 cycles a bit exact and 33 at 50 MHz, 1.0 % off; the
  I2C listing's 92 kHz inside "90 to 100"; the GPIO map equals FACTS T8;
  the pin table equals `info.yaml` and the top level's header; the five
  console steps replay (4.3).
- **The README draft's structure.** A "Limitations" section that says "No
  silicon yet", that the current chip has not run on an FPGA, that
  gate-level simulation is partial and that one proof has an assumption is
  what a sceptical reader wants to find, and most entries will not have
  one. All 43 in-tree paths it names exist on its branch. The hardening
  sentence is true of run 51012864700 (K19).
- **Links.** Every path info.md (19) and isa.md (6) name exists at
  `keyer-s5` (K26).

### 4.5 What a judge takes away after twenty minutes

The judge opens the README and meets a placeholder where the pitch should
be, then a dense and competent list: three two-thread cores, a crossbar
that passes a pin through and flips bits on the way, capture and replay, a
serializer for USB and 10BASE-T, 60 MHz, a Limitations section that is
more candid than most. They form a good opinion of the engineering and a
poor one of the finish: eight `[re-count]` marks, no picture of the chip,
no table of rates, and a vocabulary ("tile", "judge", "tier 1 pool",
"tag keyer-s0", "evidence run", decision numbers) that belongs to the
team. They cannot tell from the page what "105 protocols" means, and when
they learn that 59 are device protocols layered on SPI, I2C and UART and
that the passes are in simulation, they discount the number more than it
deserves, because nobody told them first. They spot-check five claims.
Two of the easiest to check are wrong against the repository's own files:
"No CRC hardware" (the datasheet lists three CRCs) and the CAN node's
"error counters and bus-off" (its header says not implemented); a third,
HDCP, is wrong about why it left. They open isa.md and read "version 0.3
(draft, not yet frozen)" above a description of a single 512-word core
with open questions at the end. If they try the chip, the README draft
offers a 41-minute test suite; the one-minute quickstart that would have
won them over is on another branch, runs at 12 MHz without saying why,
and fails at 60. Net: a strong design and an unusually deep verification
record, presented as an internal working state. The risk is not that the
judge disbelieves the big claims. It is that three small wrong ones, found
in the first ten minutes, make them stop trusting the rest, in an entry
whose whole case is that every claim has a reproducer.

**The five changes that would most improve the impression.**

1. **One finished README, with the quickstart at the top.** Merge the
   three READMEs; Ahan's two paragraphs; the re-counted numbers; the
   Python-only quickstart as the first command, fixed to run at 60 MHz
   (finding 8); one block diagram; one table of rates (finding 17).
2. **Correct the five statements the repository contradicts**: HDCP (2),
   "No CRC hardware" (3), the I2C NACK by pass-through (4), CAN's error
   counters (5), "No board has run" (14). Each is a one-line edit.
3. **Make isa.md describe the frozen chip** (6, 7, m1): version 4 and 3,
   a short table of what tiles 1 and 2 do differently, the six front-end
   registers, no "draft" and no open questions.
4. **Put each limit beside its headline** (10, 11, 12, 16, 23, 24):
   waits are not one slot; open-drain is safe unless PASS drives the pin;
   10BASE-T frames up to 454 bytes with unverified 802.3 figures and
   outside analogue parts; pass-through is 1 to 2 clocks, one direction,
   push-pull; 19 pins for firmware; capture is four pins and needs a free
   thread. A judge who finds a limit stated trusts the claim next to it.
5. **Explain the protocol evidence in three sentences with links** (13,
   m15): the pool is sigrok's logic-level decoders under stated rules with
   the exclusions listed; tier 2 is the stacked decoders and is counted
   apart; each pass ran on the model at 60 and 50 MHz and on the RTL,
   where the clock was often lowered. Link `heldout.md`, `catalogue.md`,
   `faults.md` and `BENCH.md`, and use plain words for "judge" and "tile".

### 4.6 Not checked

- The full `pytest tools/`, `cd test && make`, the formal proofs, yosys and
  `scripts/check_all.sh` were not run (shared machine; their results are
  taken from `docs/VERIFICATION.md`, `origin/qa:docs/NUMBERS.md` and the
  coordinator's copy of `gds_report.py`'s output for run 51012864700).
- No GitHub run was opened; run ids are quoted from AREA.md, HANDOFF.md
  and NUMBERS.md. The mutation campaign on the frozen tree has no result
  yet, so R:100-101 could not be checked at all.
- Nothing outside the repository was fetched. Claims about the
  competition post, Tiny Tapeout, the demo board, USB and 802.3 were
  checked against the FACTS rows only, and a row marked "verified" was
  taken as such.
- The browser playground was built but not opened.
- No step of info.md's "How to test" was run on a board; the five steps
  were replayed against the model with `tools/dayone/run.py`.
- `docs/DAY_ONE.md`, `docs/BENCH.md`, `docs/SERIALIZER.md` and
  `docs/CAPTURE.md` were read only where one of the four documents cites
  them.
- No other competition entry was read. Finding 21 quotes this
  repository's own file headers and AREA.md.
