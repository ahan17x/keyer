# Evidence: each claim of the README and how to check it

Every number the [README](../README.md) states, the value, and the exact
command or GitHub workflow that produces it. "The freeze's layout run" is
`gds` run 51012864700 (2026-12-22): its `src/`, `info.yaml` and `macro/`
are those of the frozen chip (git tags `rtl-freeze` and `keyer-s5`, one commit, 2026-12-22). Run ids
are those of this repository's GitHub Actions. Where a value is still
being produced the table says pending, and what it waits for.

Workflows are in [`.github/workflows/`](../.github/workflows/). A
workflow "by hand" is started from the Actions tab or with
`gh workflow run NAME.yaml -f INPUT=VALUE`.

## The timing theorem

What [PROOFS.md](PROOFS.md) proves, and where it stops (after QA's red
teams 13 and 18 and its re-check of 2026-12-28, D-110, D-112, D-118): on the core alone, with every core input
free, the slots, the commit rule of the waits, `WAITD`'s exactness, the
next PC of every instruction, the short list of what can start, stop or
hold a thread, and the command each instruction sends; at the tile,
through its own wiring, that the waits read the tile's own pin unit,
FIFOs and serializer, that every pin-writing instruction changes the pin unit's outputs
at the end of exactly its slot (but a pin a later writer of the same
cycle names) and nothing but it and the other three writers changes them,
that the host's strobes act on the thread they name, the fetch rule, and
that the host uses program memory only while both threads are stopped; at
the SPI pads, the cycle, thread and value of every write strobe; on the
pin unit, SEMANTICS 5.3 whole, and that the levels are its inputs two
cycles earlier. All for every program and every depth on both tile kinds.
Not covered: the last wires between the tile's ports and its pin unit, the
strobes and ticks from the core to the serializer and capture (the lockstep
tests and the fuzz farm compare every pad in every cycle), the program memory's address path, the host interface's
reads, the data on the tile's wires between units, the step from the parts
to the theorem (a written argument), values, the crossbar, the
serializer's own pin timing, the SRAM macro and silicon.

| Claim | Value | How to check it | Recorded in |
|---|---|---|---|
| The proved parts, on the frozen RTL | 26 of 26 tasks proved for every depth (both core kinds, both tiles, both pin units; PDR, and k-induction for `DELAY`), about a minute; 12 of them added after QA's red teams 13 and 18 | `python3 formal/timing/run.py` (needs `yosys`, `yosys-abc`, `yosys-smtbmc`, `z3`); the `timing_proof` workflow, on every push that touches `src/` or `formal/` | [PROOFS.md](PROOFS.md), "The proofs" |
| The proofs can fail | 47 planted bugs on both tile kinds: 95 runs, every one a counterexample, about two minutes. 36 of them are QA's, which the tasks of 2026-12-23 or 2026-12-24 did not catch (among them every pin edge one cycle late) | `python3 formal/timing/run.py --bugs` (`--list` shows the edits); the same workflow | [PROOFS.md](PROOFS.md), "Planted bugs" |
| Per-program trial, a demonstration of the method | 3 programs (`midi`, `tca6408a`, `microwire`) proved never to reach a `WAITD` late, for every input, when the host starts them once; nothing is claimed for the rest of `fw/` | `bash formal/timing/trial.sh` | [PROOFS.md](PROOFS.md), last section |

## The chip

| Claim | Value | How to check it | Recorded in |
|---|---|---|---|
| Size and process | 8x4 tiles, IHP 130 nm CMOS5L | `grep tiles info.yaml`; the `gds` workflow log names the `sg13cmos5l_*` cells | [`info.yaml`](../info.yaml), [AREA.md](AREA.md) |
| Three cores (tiles) | 3 | `src/config.json` `SYNTH_PARAMETERS` (`NCORES=3`, `MEM512=1`); the layout has three SRAM instances | [info.md](info.md) |
| Two threads, 16 bits, eight registers a thread | 2, 16, 8 | [isa.md](isa.md) section 1; `src/keyer_core.v` (`NTHREADS`) | [isa.md](isa.md) |
| 98 instructions, all 16 bits wide | 98 | `python3 tools/keyer_isa.py` prints "98 instructions round-trip OK" | [`tools/keyer_isa.py`](../tools/keyer_isa.py) |
| 19 pins for firmware beside the host interface | 8 bidirectional, 5 inputs, 6 outputs (of 24 pads; the other 5 are the host SPI and IRQ) | `info.yaml` `pinout`; `src/tt_um_ahan17x_keyer.v` (pins 0 to 23) | [info.md](info.md), "Pins" |
| Program memory | 512 words on tile 0, 256 on tiles 1 and 2 | `src/config.json` (`MEM512=1`); `src/tt_um_ahan17x_keyer.v` | [info.md](info.md) |
| Pass-through latency | 2 clocks after the chip samples the input pad; for an asynchronous edge 1 to 2 clock periods (17 to 33 ns at 60 MHz) | `cd formal && yowasp-sby -f xbar.sby`; `cd test && make COCOTB_TEST_FILTER=test_x2_pass_latency_two_every_pin_every_source` | [VERIFICATION.md](VERIFICATION.md) layer 5, [LATENCY.md](LATENCY.md) |
| Serializer bit timing | USB low speed 40 clocks a bit at 60 MHz; 10BASE-T 3 clocks a half-bit | `BITT` in `fw/usb_ls_device.s` and `SYMT` in `fw/eth_10bt_tx.s`, set from `CLK_HZ`; `python3 tools/keyerasm.py fw/eth_10bt_tx.s -D CLK_HZ=50000000` refuses (10BASE-T needs a multiple of 20 MHz) | [SERIALIZER.md](SERIALIZER.md) |
| CRC-5, CRC-16 and CRC-32 in the serializer | in hardware | `cd formal && ./run_ser.sh` (the CRC proofs among its twelve tasks); `cd test && make` (`test_lockstep_ser_*`) | [SERIALIZER.md](SERIALIZER.md) |
| 60 MHz, the default clock of every firmware source | 60 MHz (16.667 ns) | `src/config.json` `CLOCK_PERIOD`; `info.yaml` `clock_hz`; `CLK_HZ` in each `fw/*.s` | [info.md](info.md) |

## The layout

| Claim | Value | How to check it | Recorded in |
|---|---|---|---|
| Timing at 60 MHz, three corners | setup slack +9.517 / +7.617 / +2.079 ns (fast / typical / slow); hold +0.053 / +0.223 / +0.498 ns; 0 violations | the `gds` workflow (`.github/workflows/gds.yaml`, on every push that changes `src/`, `info.yaml` or `macro/`), then `python3 scripts/gds_report.py 51012864700 --dir SCRATCH` (downloads the run's logs, about 300 MB, and prints slack per corner) | [AREA.md](AREA.md), run 51012864700 |
| Utilisation | 75.9 % of the block (standard cells 73.7 %); 56,862 standard cells and 3 SRAM macros | `scripts/gds_report.py` as above; the `gds` job log's last `DPL-0009 Utilization` line | [AREA.md](AREA.md) |
| Slew, capacitance, fanout | 0, 0, 0 | `scripts/gds_report.py`; the `gds` job log ("No max slew violations found", "No max cap violations found") | [AREA.md](AREA.md) |
| Routing DRC, LVS, antenna | 0, 0, 0 | `scripts/gds_report.py`; the `gds` job log ("Check for LVS errors clear.") | [AREA.md](AREA.md) |
| Tiny Tapeout precheck | all ten checks pass | the `precheck` job of the `gds` workflow; `scripts/gds_report.py` prints its table | [AREA.md](AREA.md) |
| Magic DRC: every marker inside an SRAM macro's box | 116,527 markers, 0 outside the three macro boxes (run 51153295665) | the `magic` workflow by hand (`.github/workflows/magic.yaml`, input `run_ids`), `scripts/magic_check.py` | [AREA.md](AREA.md) |
| Power grid connected over the SRAM macros | 27 shorts on 18 macro obstruction rectangles, 0 problems; both nets connected; worst IR drop 0.467 mV (VPWR), 0.421 mV (VGND); the cut-rail self-test refused (run 51153302734) | the `pdn_check` workflow by hand (`.github/workflows/pdn_check.yaml`; `scripts/pdn_check.py`, `scripts/pdn_check.tcl`); `python3 -m pytest tools/test_pdn_check.py -q` | [VERIFICATION.md](VERIFICATION.md) section 7, "Power-grid connectivity"; [AREA.md](AREA.md) |

## Verification

| Claim | Value | How to check it | Recorded in |
|---|---|---|---|
| The RTL in lockstep with the golden model, every cycle from reset, all three tiles | 111 cocotb tests in 21 modules, 0 failed; 71 of them run in lockstep, the other 40 check the pads and registers against stated values (default build 107 passed and 4 skipped; three tiles 109 and 2; the chip's own build, three tiles with 512 words on tile 0, 110 and 1) | `cd test && make`; the chip's build: `cd test && make NCORES=3 MEM512=1`; the `test` and `check` workflows on every push | [VERIFICATION.md](VERIFICATION.md) layer 4 |
| Formal proofs: FIFO, pin unit, core, capture and replay, serializer, crossbar | all pass | `cd formal && yowasp-sby -f pins.sby && yowasp-sby -f fifo.sby && ./run_core_pdr.sh && yowasp-sby -f capture.sby && ./run_ser.sh && yowasp-sby -f xbar.sby`; all of them: `bash scripts/check_all.sh` (the `check` workflow) | [VERIFICATION.md](VERIFICATION.md) layer 5 |
| Tiles 1 and 2 equal the tile they were taken from, with one fix | 5,724 of 5,724 points; the fix proved under one stated assumption | `bash formal/legacy_s0/equiv.sh`; `bash formal/legacy_s0/fix.sh all` (both in `scripts/check_all.sh`) | [VERIFICATION.md](VERIFICATION.md) section 6c |
| The hardened netlist equals the RTL as synthesis reads it | 15,312 of 15,312 points proved; 4,952 of 4,952 netlist flops paired; 5 planted bugs caught, 1 equivalent edit passes; 32 of QA's wrong designs (red teams 14 and 19), 24 of which an earlier version of the check passed, all refused (`lec` run 51929305443 on the freeze's layout run, 2026-12-26). Not covered: the macros' insides, timing, and simulation semantics outside the refused kinds (listed in `formal/lec/README.md`) | `bash formal/lec/run.sh NETLIST` (method: [`formal/lec/README.md`](../formal/lec/README.md)); `python3 -I formal/lec/plant.py NETLIST OUTDIR` for the planted bugs, `formal/lec/qa_controls.sh` for QA's; the `lec` workflow (`.github/workflows/lec.yaml`) runs all of them after every successful `gds` run, and by hand with input `gds_run` | [VERIFICATION.md](VERIFICATION.md) section 6d |
| The whole suite on the hardened netlist | 109 of the 111 tests run on the netlist and all 109 pass (result files: 109 passes, none skipped or errored); 2 cannot run there (reasons in VERIFICATION section 7) (`gl_full` run 51659526282 on the freeze's layout run, 2026-12-24, with the checks QA's red team 15 asked for; the earlier run 51370192306 gave the same counts, and so did a repeat with the last firmware merged, run 52209135515 on 2026-12-28 UTC, the timing row below included). Netlist-side controls in the same run: the IRQ pad floating and a stuck program counter bit both fail at the pads. At the freeze's layout run, the template's gate-level job: 35 passed, 71 skipped, 0 failed of 106 | the `gl_full` workflow by hand (`.github/workflows/gl_full.yaml`, input `gds_run`), its `gl` jobs; on the RTL through the same pads-only harness: `cd test && make KEYER_PADS_ONLY=1 NCORES=3 MEM512=1`; the template's job: `gl_test` in the `gds` workflow | [VERIFICATION.md](VERIFICATION.md) section 7 |
| Timing simulation with the layout's delays | 13 tests pass at each of the three corners (fast, typical, slow), locally and in `gl_full` run 51659526282 (39 passes; every one of the 51,737 cell delays the netlist can take is matched, per corner, the SRAMs' included). Controls in the same run: an SDF without the flops' delays is refused, and a netlist with delays twice the slow corner's fails at the pads | `gl_full`'s `delays` and `timing` jobs (`test/sdf_delays.py` writes the layout's SDF delays into the netlist) | [VERIFICATION.md](VERIFICATION.md) section 7b |
| The protocol catalogue on the hardened netlist, through the pads | 109 of 109 judges pass without delays (`gl_catalogue` run 51659529779); with the layout's delays, a pre-registered draw of 12 at three corners, 36 of 36 (`gl_sdf` run 51424814245, without the SRAMs' output delay, which timing analysis covers). **Extension, not part of the pre-registered draw:** the other 97 judges at the same three corners, the SRAMs' delay included, 291 of 291 (22,514,259 cycles compared; five `gl_sdf_ext` runs, 2026-12-26). Setup and hold windows are not simulated | the `gl_catalogue` workflow by hand; the extension: `gl_sdf_ext` by hand with input `batch` 1 to 5; `python3 tools/gl_catalogue.py sdf-ext` lists the batches (6 is the draw) | [GATELEVEL.md](GATELEVEL.md), [GL_SDF.md](GL_SDF.md) |
| Receive tolerance: transmitter clock offset the receivers take | low-speed USB +68,000 / -69,000 ppm (USB 2.0: a low-speed device transmits within 15,000 ppm); 10BASE-T +200,000 / -250,000 ppm; 10BASE-T jitter 16.5 ns between consecutive edges; at every boundary no frame fails at the last value and some fail at the next | `python3 -m pytest tools/test_rx_tolerance.py -q` (Verilator 5; 109 cases, about 20 s); the `rx_tolerance` workflow (`.github/workflows/rx_tolerance.yaml`) | [RX_TOLERANCE.md](RX_TOLERANCE.md); [VERIFICATION.md](VERIFICATION.md) layer 11; FACTS U1, U25, U26 (fetched), E1, E15 (unverified) |
| Mutation testing of the suite on the frozen RTL | 3,478 mutants (every RTL file but the macro models and the keyer-s0 copies, of which only the core, `keyer_s0_core.v`, is mutated): 3,340 killed, 0 survived; 135 equivalent, of which 63 proved by Yosys and 72 on a written reason (28 of those rows also carry a reset-sequence miter proof from an earlier campaign on the same line); 3 do not compile. Runs 51237659057, 51237673114, 51237686716, 51237699989, 51324891520, 51423160652 and 51449484427 on `rtl-freeze`'s RTL (the last on master 2d92177, whose `src/` is identical), one serializer proof rerun locally; rows in `docs/mutation_full.jsonl` | the `mutation` workflow (`.github/workflows/mutation.yaml`); `python3 tools/mutate.py report --expected RESULTS...` on its result files; `python3 tools/mutate.py prove-equivalents RESULTS` for the survivors; written reasons in `tools/mutate_equivalents.md` | [VERIFICATION.md](VERIFICATION.md) layer 8 |

## The protocols

| Claim | Value | How to check it | Recorded in |
|---|---|---|---|
| Protocols passing hidden tests written from the protocol | 105: 45 of 45 in tier 1, the USB HID keyboard, 59 of 60 in tier 2 | `python3 -m pytest tools/judges -q` (with sigrok-cli installed); the `protocols` workflow (`.github/workflows/protocols.yaml`): job `judges` on the golden model on every push, job `rtl` on the RTL nightly and by hand; the count: `ls tools/judges/test_judge_*.py` | [PROTOCOLS.md](PROTOCOLS.md) |
| The one tier 2 fail | HDCP: passed its hidden test, then withdrawn because its specification requires a licence to implement | [PROTOCOLS.md](PROTOCOLS.md), tier 2 row 27 | [PROTOCOLS.md](PROTOCOLS.md) |
| Learning a wire format from recordings (an experiment, in simulation) | 8 of 20 drawn protocols learned, predicted 5; 11 declined; `dcf77` counted a fail (GitHub failed its job; run again, 2 of 3 trials, a fail either way); the `morse` and `gray` disclosures are beside the results (`learn` run 51655991321) | `docs/learn_run.json` holds every result; the learner's SHA-256 (`5eef8544...`) is that of `tools/keyerlearn.py`; `python3 -m pytest tools/test_keyerlearn.py tools/test_learn_rig.py` | [LEARN.md](LEARN.md) section 11 |
| The quickstart and the playground | both commands run in under a minute on the model at its default 12 MHz, and the browser playground gives the command line's output | `python3 tools/quickstart.py`, `python3 tools/quickstart.py flip`; `python3 -m pytest tools/test_quickstart.py -q`; the `playground` workflow | [`tools/quickstart.py`](../tools/quickstart.py) |

## QA

| Claim | Value | How to check it | Recorded in |
|---|---|---|---|
| Fuzzed cycles of the frozen RTL against the model | 56.27 billion compared cycles (55,597.4 million on the RTL, 674.3 million on the gate-level netlist of the freeze's layout run), 0 divergences in the chip, as of 2026-12-27; the farm reported two, both faults of its harness (`docs/QA.md`, "The two divergences on the frozen tree") | the QA session's files: `python3 tools/qa/fuzz_tally.py` (reads `test/qa/fuzz/ledger.json`); the farm ran as a workflow on QA's branch of the development repository | `docs/QA.md` |
| QA's gate on the frozen tree | pass | `test/qa/run_all.sh --full` | `docs/QA.md` |
| QA's findings and how each was resolved | every finding fixed or settled in the contract | | [VERIFICATION.md](VERIFICATION.md), "QA findings and how each was resolved" |

## Hardware

| Claim | Value | How to check it | Recorded in |
|---|---|---|---|
| No silicon yet | none fabricated | | |
| What has run on a board | the FPGA build of the single-tile chip frozen on 2026-12-11, on a Tang Primer 25K, 2026-12-14 and 2026-12-15: bring-up, self-test, OLED, LEDs, buzzer, an AD3 capture, and the song (MIDI 5,708 of 5,708 messages with the right bytes, buzzer 199,602 of 199,602 edges within 2.76 us of the plan) | `bash fpga/tangprimer25k/build.sh` (`NCORES=3` for the three-tile chip), `openFPGALoader -b tangprimer25k fpga/tangprimer25k/build/keyer.fs`, then the steps of BENCH.md | [BENCH.md](BENCH.md) sections 2 and 4 |
| The three-tile chip on the FPGA | the frozen `src/` on a Tang Primer 25K at 50 MHz, 2026-12-24 to 2026-12-27. Sending: 60 of 60 protocols on the fourth filmed take of the sweep; the three filmed before it did not pass (interrupted at 33 of 60; 31 of 60, with 27 rows that have no recording; 59 of 60). A pass is the protocol's own check on the recording and every driven line's edges as the golden model's, within 2 samples and 0.5 % of the distance (a pull-up's rise up to 2 us late). Receiving: 21 of 21 rows on the second run, 19 on the first (the 21 of 51 receive rows that the AD3 can play; 30 were not played). Also three cores at once, fault injection, capture and replay (a fail, then a pass), a USB keyboard on a Mac (a fail, then a pass), I2C Fast-mode at 378.8 kHz measured, and 10BASE-T transmit from a 60 MHz build into one real port, a dock's (BENCH 8.16): it linked on Keyer's link pulses and `tcpdump` holds 5 of 5 frames byte for byte; one run, through a 100 ohm resistor in each line, so not a compliant signal in level or shape. Its link pulses come 16.0002 ms apart by the AD3's clock, with no port connected (BENCH 8.17). Not run: BENCH 8.2, 8.3, 8.5's LED version, and receive from a real Ethernet port | `python3 tools/evening.py sweep` (the other runs: BENCH.md 8) with the board and the AD3 wired as BENCH.md 8.1; the recordings are in `captures/bench_1225/` and `captures/bench/` | [bench_1225.md](bench_1225.md), [bench_marathon.md](bench_marathon.md), [bench_rx.md](bench_rx.md), [BENCH.md](BENCH.md) section 8 |
