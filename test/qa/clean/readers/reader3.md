# First-time reader report: Keyer (reader r3)

Copy read: `/private/tmp/claude-501/s/609764861418/scratchpad/readers/r3/keyer` (no git history).
Read: `README.md` and the docs it links to: mainly `docs/info.md` (all of it), `docs/EVIDENCE.md` and `docs/SETUP.md` (all of each), plus the start of `docs/DAY_ONE.md` and a grep of it for run times. I did not open the other linked docs, which are long (SEMANTICS 1,537 lines, BENCH 1,977, VERIFICATION 1,093, AREA 994 and others). I did not follow any link inside the linked docs. I opened no source code apart from what the playground page loads (`glue.py`, `files.json`, `catalogue.json`) and the listing the assembler step wrote.
Machine: macOS, `python3` = Apple's 3.9.6. Homebrew has 3.13 and 3.14, and `micropython` and `iverilog` are installed. There is no `pip` on PATH.

## 1. What the chip does

Keyer is a Tiny Tapeout design for IHP's 130 nm process that puts three small 16-bit processors, each running two hardware threads, behind an SPI port that a host uses to load and control them. The processors are built so that every instruction takes a fixed, known time slot and there are no interrupts or caches, so firmware can bit-bang serial protocols such as UART, SPI, I2C, CAN, JTAG and SWD with timing you can read off the program listing. A pin crossbar decides which core drives each output, can copy an input straight to an output, and can invert chosen bits in flight, so the chip can sit in the middle of a link and inject faults or let its own cores talk to each other. Each core can also record timestamped edges on four pins into its program memory and play them back, which makes it a small logic analyser and pattern generator, and a serializer block handles the bit level of low-speed USB, 10BASE-T and a fast SPI master. The design has been hardened at 60 MHz and checked against a separate cycle-exact Python model, formal proofs and protocol tests, but no silicon exists yet and only an older single-core version has run on an FPGA.

## 2. The steps

All steps were run from the repository root.

| # | Instruction exactly as written | What I did | What happened | As promised? |
|---|---|---|---|---|
| 1 | `python3 tools/quickstart.py        # one core sends a line of UART; the bytes are decoded, a waveform is written` | Ran it as written (Apple Python 3.9.6). | Exit 0, 5.4 s. `decoded on the line (uio0):  'Hello Keyer!'`, `core 2 received: 'Hello Keyer!'`, `OK: the line decodes to the text, and core 2 received it unchanged.` It wrote `keyer_quickstart.vcd` (2,260 bytes, signals `tx`, `line_flipped`, `line_clean`, `flip`). | Yes. The output also shows a third core receiving the line, which the README comment does not mention. |
| 2 | `python3 tools/quickstart.py flip   # a second core flips one bit as it passes through; a third core receives it and reports the error` | Ran it as written. | Exit 0, 10.9 s. `core 1 flipped: the stop bit of byte 6 ('K')`, with an ASCII drawing of the clean and flipped bit sequences, then `CAUGHT: core 2's receiver reported the corrupted byte to the host.` It wrote `keyer_quickstart_flip.vcd`. | Yes. |
| 3 | "Each writes a `.vcd` waveform into the current directory." | Listed the directory and read the VCD headers. | Both files are present and valid VCD (`$timescale 1ns`). I had no viewer, so I did not look at the waveforms. | Yes. |
| 4 | `python3 tools/playground.py build` | Ran it. | Exit 0, about 1 s. `27 entries -> site/playground/catalogue.json`. It also wrote `files.json` and a `py/` folder of tool and firmware sources. | Yes. |
| 5 | `python3 -m http.server -d site` and open `http://localhost:8000/playground/` | Started the server in the background (port 8000 was free) and used curl to fetch the page and everything it loads. Then I stopped the server. | `/playground/` returned 200 (13,151 bytes). `catalogue.json`, `files.json`, `glue.py`, `py/tools/*.py` and `py/fw/*.s` all returned 200. The site root `/` returned 200 (73 KB). The Pyodide script `https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.js` returned HTTP 200. I cannot run JavaScript or Pyodide, so I could not check that the page actually runs. As a stand-in I ran the CLI that `glue.py` says the page mirrors, `python3 tools/playground.py run ad5626 --json`: it printed JSON with waveforms in 9 s. | Partly checked: every file is served, but nothing ran in a browser. |
| 6 | `pip install cocotb pytest` | First ran it literally. Then, as the README implies installing packages, I created a venv in r3 with Homebrew's Python 3.13 (the README asks for 3.11 or later) and ran `venv/bin/pip install cocotb pytest`. | Literal command: `command not found: pip`, exit 127. In the venv: exit 0, cocotb 2.1.0 and pytest 9.2.0. | No as written (no `pip`, and the default `python3` is 3.9). Yes in a venv. |
| 7 | `python3 -m pytest tools/ -q          # assembler, golden model, firmware on the model (about 40 min on a GitHub runner)` | Not run here (long). | n/a | n/a |
| 8 | `cd test && make                      # cocotb: the RTL in lockstep with the golden model` | Not run here (long; this run's rules exclude it). | n/a | n/a |
| 9 | `python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing` | Ran it as written. Then I repeated it with the listing path inside r3, and once without `--check-timing`. | Exit 0. It printed `uart.s: 4 WAITD checked, 0 faults` and four `ok` lines (for example `line 39 (waitd 1): 1 slot of 260, period 521`). **No listing file was written**: `/tmp/uart.lst` does not exist, and the same happened with a path inside r3. Without `--check-timing` the listing is written (5,050 bytes) and the assembler prints `43 words (8% of 512)`. | **No.** The README says "read its listing and its timing check", but with `--check-timing` the `-l` listing is silently not produced. |
| 10 | `python3 tools/dayone/run.py` ("it needs the `micropython` binary") | Ran it (micropython was already installed). | Exit 0, 131 s. The output starts `board side: micropython 3.4.0; MicroPython v1.29.0`, runs five sections (boot, selftest, uart, uartcap, i2c) and ends `5 steps, 131 s, PASS`. The id, selftest, UART, capture-decode and I2C outputs match the console blocks in `docs/info.md`. | Yes. The README does not say it takes about two minutes; DAY_ONE.md does. |
| 11 | `bash scripts/check_all.sh` (Layout section: "runs every check except mutation testing") | Not run here: it includes the cocotb suite and the formal proofs (long). | n/a | n/a |

## 3. Where I got stuck or was unsure

**The steps themselves**

1. **The listing is not written when `--check-timing` is given.** README: "Assemble a program and read its listing and its timing check: `python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing`". The command prints the timing check and exits 0, but no `/tmp/uart.lst` appears. Without `--check-timing` the listing is written. This looks like a bug in `keyerasm.py`, or else the README line is wrong.
2. **`pip install cocotb pytest` fails on this Mac** with `command not found: pip`. The README also says "Python 3.11 or later", but on macOS `python3` is Apple's 3.9.6. The README does not say to make a venv or which Python to use. `docs/SETUP.md` instead says to build `.venv` with `python@3.13` and also install `yowasp-yosys`, and it notes that `test/Makefile` looks for `.venv/bin`. So a reader who follows the README's own `pip` line, even in a venv with another name, may not get a working `make`. The README and SETUP.md give different recipes.
3. **The run times disagree.** The README says `pytest tools/` takes "about 40 min on a GitHub runner". `docs/SETUP.md` says `bash scripts/check_all.sh` runs "every check, about two minutes", and the README says check_all runs every check except mutation testing, which includes the 40-minute pytest suite. The README gives no time at all for `cd test && make` or `tools/dayone/run.py` (131 s here).
4. **Playground: "The same runs in a browser"** is not quite what the build produces. It builds a catalogue of 27 protocol entries (`ad5626`, `flexray`, `spdif`, `uart`, ...), not just the two quickstart runs. I could not run Pyodide, so I cannot say whether the page works.
5. **The playground page's GitHub links look wrong.** `site/playground/index.html` links to `https://github.com/ahan17x/keyer/blob/fw/docs/isa.md` and `.../blob/fw/docs/faults.md`. `blob/fw/` treats `fw` as a branch name, which looks like a mistake (I would expect `master` or `main`). I did not fetch GitHub to check.
6. **Pin names.** The quickstart prints the UART line on `uio0` and `uio2`, but `docs/info.md`'s firmware table says `uart.s` transmits on `uo[2]` and receives on `ui[3]`. The quickstart presumably moves the pins, but nothing says so.
7. **`micropython` is needed for `tools/dayone/run.py`,** and the README says only "it needs the `micropython` binary". There is no install hint, and `docs/SETUP.md` does not mention it.

**Unclear wording and numbers in the README**

8. **The opening is unfinished.** "**[First paragraph: Ahan writes this.]**" and "**[How the project was made, including AI use: Ahan writes this.]**" are placeholders. The competition table points "How AI tools were used" at the second one.
9. **Terms come before they are explained.** The "timing theorem" paragraph comes before "Keyer in one minute" and uses *slot*, *thread*, `WAITD`, `STOP`, *deadline*, *tile kinds*, *the crossbar*, *the serializer* and *the SRAM macro* before any of them is introduced. It is also one very long sentence. The "In numbers" list uses *corners*, *slack*, *LVS*, *antenna*, *precheck*, *lockstep*, *golden model*, *divergences* and *mutation* without explanation.
10. **"Tile" means two things.** The README says "8x4 Tiny Tapeout tiles" and then "(The documents call a core a *tile*; that is not Tiny Tapeout's unit of area.)". So "tile" means a unit of chip area in one sentence and a processor in another. The README says "core" and the linked docs say "tile" for the same thing.
11. **"cores 1 and 2 ... are the core of the chip's first three-core design with one fix"**: the reader has not been told there was an earlier three-core design, or what the fix was.
12. **The test counts do not line up at first sight.**
    - "**111 cocotb tests** run the RTL in lockstep ... on all three cores", but EVIDENCE.md says the default build runs 107 and skips 4, the three-tile build runs 109 and skips 2, and the chip's own build runs 110 and skips 1. So not all 111 run on three cores.
    - The Gate level bullet says "109 of the 111 tests run on the hardened netlist". The Results section says "35 tests run through the pads alone, 71 skipped, 0 failed, of the 106 that run had", and Limitations says "35 of the 106 tests". Here 106 versus 111, and "the 106 that run had", are confusing.
13. **Pin counts.** The README says "19 pins for firmware (8 bidirectional, 5 inputs, 6 outputs)". `docs/info.md` speaks of "the 14 output pins" and reading "any of the 24", and its pin table numbers firmware pins 0 to 23, including the host SPI pins. Three different counts (19, 14 and 24) for "pins" are confusing until you read the table.
14. **Capture size.** The README says "up to 511 on core 0, 255 on cores 1 and 2, less the firmware's words", while program memory is 512 and 256 words. The off-by-one is not explained in the README.
15. **Claims a reader of this copy cannot check.** The README says "This repository is a cleaned-up release", and EVIDENCE.md backs numbers with GitHub run ids, the git tag `rtl-freeze`, "branch `qa`" and "master 2d92177". The fuzz count (9.17 billion cycles) is checkable only "on branch `qa`". None of this can be checked without the GitHub repository and its history.
16. **Process files are still in the release.** The README calls this "a cleaned-up release", and `docs/SETUP.md` says the `CLAUDE.md` instruction file and the handoff file "are process files and are not part of this release". Yet `CLAUDE.md`, `docs/HANDOFF.md`, `WORKLOG.md` (1,496 lines), `.claude/` and `test/qa/` are all at or near the root of this copy.
17. **Relative links only work on GitHub.** The badges (`../../workflows/gds/badge.svg`) and the `gds` workflow link (`../../actions/workflows/gds.yaml`) point outside the repository.
18. **Odd phrasing in the summary.**
    - "on a shared bus such as I2C a third core can break a transfer instead, as a faulty device would (holding SDA low through an address bit gives a NACK for addresses from 0x40 up)" is dense for a summary.
    - "10BASE-T ... 12 of whose 15 figures are not yet checked against the standard" leaves the reader unsure whether the 10BASE-T feature can be trusted.

## 4. What I expected in the README and did not find

- A plain first paragraph on what Keyer is and why (it is a placeholder), and the "How it was made" / AI-use section (also a placeholder).
- A block diagram, and a short pinout table in the README itself (the table is only in `docs/info.md`).
- The expected output of the quickstart, or a screenshot, and how to open the `.vcd` files. GTKWave and Surfer are named only in the program's own output.
- Python environment guidance: a venv, which Python, `.venv` versus any other name. Also a full list of what the toolchain needs (Verilator, yowasp-yosys, z3, micropython), which is only partly in SETUP.md.
- Run times for `cd test && make`, `tools/dayone/run.py` and `check_all.sh`, consistent with SETUP.md.
- A glossary for terms like slot, tile, corner, LVS, golden model and lockstep.
- Which Tiny Tapeout shuttle the chip is on and when silicon is expected, and how someone could get a chip or demo board.
- How to run the FPGA build (it is mentioned only under Limitations, with a pointer to BENCH.md).
- How to contribute or report an issue, and a contact.
